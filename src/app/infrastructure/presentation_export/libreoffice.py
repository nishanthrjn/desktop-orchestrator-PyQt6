"""LibreOffice detection and cancellable headless PPTX conversion."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.domain.enums import PdfExportOverwritePolicy
from app.domain.presentation_export_models import (
    BackendInfo, PresentationOptions, PresentationToPdfResult,
)
from app.application.services.pdf_export_file_naming import sanitize_pdf_stem


class LibreOfficeDetector:
    def detect(self, configured_path: Path | None = None) -> BackendInfo:
        candidates: list[Path] = []
        if configured_path:
            candidates.extend(_windows_console_candidates(Path(configured_path)))
        located = (
            shutil.which("soffice.com")
            or shutil.which("soffice")
            or shutil.which("soffice.exe")
        )
        if located:
            candidates.extend(_windows_console_candidates(Path(located)))
        for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if root:
                program = Path(root) / "LibreOffice" / "program"
                candidates.extend((program / "soffice.com", program / "soffice.exe"))
        checked: set[str] = set()
        for candidate in candidates:
            key = os.path.normcase(str(candidate.resolve(strict=False)))
            if key in checked:
                continue
            checked.add(key)
            if candidate.is_file():
                version = self._version(candidate)
                return BackendInfo(True, executable=candidate.resolve(), version=version,
                                   message=f"LibreOffice found: {candidate}")
        return BackendInfo(False, message="LibreOffice/soffice was not found.")

    @staticmethod
    def _version(executable: Path) -> str | None:
        try:
            result = subprocess.run(
                [str(executable), "--version"], capture_output=True, text=True,
                timeout=10, shell=False, creationflags=_NO_WINDOW,
            )
            return (result.stdout or result.stderr).strip() or None
        except (OSError, subprocess.SubprocessError):
            return None


class LibreOfficePresentationConverter:
    def __init__(self, detector: LibreOfficeDetector) -> None:
        self._detector = detector

    def get_backend_info(self, configured_path: Path | None = None) -> BackendInfo:
        return self._detector.detect(configured_path)

    def convert_to_pdf(
        self, input_pptx: Path, output_dir: Path, options: PresentationOptions,
        *, is_cancelled: object,
    ) -> PresentationToPdfResult:
        backend = self.get_backend_info(options.soffice_path)
        if not backend.available or backend.executable is None:
            return PresentationToPdfResult(False, error_message=backend.message)
        output_dir.mkdir(parents=True, exist_ok=True)
        final = output_dir / f"{sanitize_pdf_stem(input_pptx.name)}.pdf"
        if final.exists() and options.effective_overwrite_policy == PdfExportOverwritePolicy.SKIP:
            if final.stat().st_size > 0:
                return PresentationToPdfResult(True, final, stdout="Existing PDF reused by Skip policy.")
        work: Path | None = None
        staged: Path | None = None
        process: subprocess.Popen[str] | None = None
        try:
            # LibreOffice is not consistently long-path aware on Windows. Keeping
            # its profile and generated filename below the system temp root avoids
            # native crashes for presentations with long names/output folders.
            work = Path(tempfile.mkdtemp(prefix="pptx-lo-"))
            command = build_libreoffice_command(backend.executable, input_pptx, work)
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, shell=False, creationflags=_NO_WINDOW,
            )
            elapsed = 0.0
            while process.poll() is None:
                if is_cancelled():  # type: ignore[operator]
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    return PresentationToPdfResult(False, cancelled=True,
                                                   error_message="Conversion cancelled.")
                try:
                    process.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    elapsed += 0.1
                    if elapsed >= options.timeout_seconds:
                        process.kill()
                        return PresentationToPdfResult(False, error_message="LibreOffice conversion timed out.")
            stdout, stderr = process.communicate()
            generated = work / f"{input_pptx.stem}.pdf"
            if process.returncode != 0:
                return PresentationToPdfResult(False, exit_code=process.returncode,
                                               stdout=stdout, stderr=stderr,
                                               error_message=_exit_failure_message(process.returncode))
            if not generated.is_file() or generated.stat().st_size <= 0:
                return PresentationToPdfResult(False, exit_code=process.returncode,
                                               stdout=stdout, stderr=stderr,
                                               error_message="LibreOffice did not create a non-empty PDF.")
            if final.exists():
                if options.effective_overwrite_policy != PdfExportOverwritePolicy.OVERWRITE:
                    return PresentationToPdfResult(False, error_message="Generated PDF already exists.")
            descriptor, staged_name = tempfile.mkstemp(
                prefix=".pptx-pdf-", suffix=".tmp", dir=output_dir
            )
            os.close(descriptor)
            staged = Path(staged_name)
            shutil.copyfile(generated, staged)
            if staged.stat().st_size != generated.stat().st_size:
                raise OSError("Staged PDF verification failed.")
            # The staged file is on the destination volume, so replacement is
            # atomic even when the LibreOffice work directory is on another drive.
            os.replace(staged, final)
            staged = None
            return PresentationToPdfResult(True, final, process.returncode, stdout, stderr)
        except OSError as exc:
            return PresentationToPdfResult(False, error_message=f"Could not run LibreOffice: {exc}")
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)


def build_libreoffice_command(executable: Path, input_pptx: Path, output_dir: Path) -> list[str]:
    # A fresh profile avoids inherited trusted locations and user macro settings.
    profile_uri = (output_dir / ".lo-profile").resolve().as_uri()
    return [
        str(executable), f"-env:UserInstallation={profile_uri}", "--headless",
        "--nologo", "--nodefault", "--nolockcheck", "--norestore",
        "--convert-to", "pdf", "--outdir", str(output_dir),
        str(input_pptx),
    ]


def _windows_console_candidates(candidate: Path) -> tuple[Path, ...]:
    if candidate.name.lower() == "soffice.exe":
        console = candidate.with_suffix(".com")
        if console.is_file():
            return console, candidate
    return (candidate,)


def _exit_failure_message(exit_code: int) -> str:
    unsigned = exit_code & 0xFFFFFFFF
    detail = f"{exit_code} (0x{unsigned:08X})"
    if unsigned == 0xC0000409:
        return (
            f"LibreOffice terminated unexpectedly with exit code {detail}. "
            "Retry after updating or repairing LibreOffice."
        )
    return f"LibreOffice returned a non-zero exit code: {detail}."


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
