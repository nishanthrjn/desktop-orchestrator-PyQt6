from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.domain.enums import PdfExportOverwritePolicy
from app.domain.presentation_export_models import BackendInfo, PresentationOptions
from app.infrastructure.presentation_export.libreoffice import (
    LibreOfficeDetector, LibreOfficePresentationConverter, build_libreoffice_command,
)
from app.infrastructure.presentation_export.validation import validate_pptx


def make_pptx(path: Path, slides: int = 2) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("ppt/presentation.xml", "<p:presentation/>")
        for index in range(1, slides + 1):
            archive.writestr(f"ppt/slides/slide{index}.xml", "<p:sld/>")


class PresentationValidationBackendTests(unittest.TestCase):
    def test_validates_pptx_and_counts_slides(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deck.pptx"; make_pptx(path, 3)
            source = validate_pptx(path)
            self.assertEqual(source.slide_count, 3)

    def test_rejects_extension_only_and_corrupt_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.pptx"; path.write_bytes(b"bad")
            with self.assertRaises(ValueError): validate_pptx(path)

    def test_detector_accepts_configured_executable_and_command_is_argument_list(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "soffice.exe"; executable.write_bytes(b"")
            with patch.object(LibreOfficeDetector, "_version", return_value="24.2"):
                info = LibreOfficeDetector().detect(executable)
            self.assertTrue(info.available); self.assertEqual(info.version, "24.2")
            command = build_libreoffice_command(executable, Path("unsafe name.pptx"), Path("out"))
            self.assertIsInstance(command, list); self.assertNotIn("shell", " ".join(command))
            self.assertEqual(command[-1], "unsafe name.pptx")

    def test_detector_prefers_console_launcher_next_to_configured_executable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "soffice.exe"; executable.write_bytes(b"")
            console = root / "soffice.com"; console.write_bytes(b"")
            with patch.object(LibreOfficeDetector, "_version", return_value="26.2"):
                info = LibreOfficeDetector().detect(executable)
            self.assertEqual(info.executable, console.resolve())
            self.assertEqual(info.version, "26.2")

    def test_converter_reports_missing_backend_without_starting_subprocess(self) -> None:
        detector = LibreOfficeDetector()
        with patch.object(detector, "detect", return_value=BackendInfo(False, message="missing")):
            result = LibreOfficePresentationConverter(detector).convert_to_pdf(
                Path("deck.pptx"), Path("out"),
                PresentationOptions(effective_overwrite_policy=PdfExportOverwritePolicy.SKIP),
                is_cancelled=lambda: False,
            )
        self.assertFalse(result.success); self.assertEqual(result.error_message, "missing")

    def test_converter_handles_nonzero_exit_and_missing_pdf(self) -> None:
        class Detector:
            def detect(self, configured_path=None):
                return BackendInfo(True, executable=Path("soffice.exe"), version="test")

        converter = LibreOfficePresentationConverter(Detector())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / "deck.pptx"; source.write_bytes(b"pptx")
            cases = ((7, False, "non-zero"), (0, False, "non-empty PDF"),
                     (0, True, "non-empty PDF"))
            for return_code, create_empty_pdf, expected in cases:
                class Process:
                    def __init__(self, command, **kwargs):
                        self.returncode = return_code
                        if create_empty_pdf:
                            Path(command[command.index("--outdir") + 1], "deck.pdf").touch()
                    def poll(self): return self.returncode
                    def communicate(self): return ("stdout", "stderr")
                with self.subTest(return_code=return_code, empty=create_empty_pdf), patch(
                    "app.infrastructure.presentation_export.libreoffice.subprocess.Popen", Process
                ):
                    result = converter.convert_to_pdf(
                        source, root / f"out-{return_code}", PresentationOptions(),
                        is_cancelled=lambda: False,
                    )
                    self.assertFalse(result.success)
                    self.assertIn(expected, result.error_message)

    def test_converter_cancellation_terminates_process(self) -> None:
        class Detector:
            def detect(self, configured_path=None):
                return BackendInfo(True, executable=Path("soffice.exe"), version="test")

        class Process:
            terminated = False
            returncode = None
            def __init__(self, command, **kwargs): pass
            def poll(self): return None
            def terminate(self): Process.terminated = True
            def wait(self, timeout=None): return 0
            def kill(self): pass

        with tempfile.TemporaryDirectory() as directory, patch(
            "app.infrastructure.presentation_export.libreoffice.subprocess.Popen", Process
        ):
            root = Path(directory); source = root / "deck.pptx"; source.write_bytes(b"pptx")
            result = LibreOfficePresentationConverter(Detector()).convert_to_pdf(
                source, root / "out", PresentationOptions(), is_cancelled=lambda: True,
            )
        self.assertTrue(result.cancelled)
        self.assertTrue(Process.terminated)

    def test_converter_uses_short_external_workdir_and_stages_final_pdf(self) -> None:
        class Detector:
            def detect(self, configured_path=None):
                return BackendInfo(True, executable=Path("soffice.com"), version="test")

        work_directories: list[Path] = []

        class Process:
            returncode = 0
            def __init__(self, command, **kwargs):
                work = Path(command[command.index("--outdir") + 1])
                work_directories.append(work)
                (work / "deck.pdf").write_bytes(b"%PDF-generated")
            def poll(self): return self.returncode
            def communicate(self): return ("converted", "")

        with tempfile.TemporaryDirectory() as directory, patch(
            "app.infrastructure.presentation_export.libreoffice.subprocess.Popen", Process
        ):
            root = Path(directory); source = root / "deck.pptx"; source.write_bytes(b"pptx")
            output = root / "a-very-long-presentation-output-name" / "pdf"
            result = LibreOfficePresentationConverter(Detector()).convert_to_pdf(
                source, output, PresentationOptions(), is_cancelled=lambda: False,
            )
            self.assertTrue(result.success)
            self.assertEqual(result.pdf_path.read_bytes(), b"%PDF-generated")
            self.assertNotEqual(work_directories[0].parent, output)
            self.assertEqual(list(output.glob(".pptx-pdf-*.tmp")), [])


if __name__ == "__main__": unittest.main()
