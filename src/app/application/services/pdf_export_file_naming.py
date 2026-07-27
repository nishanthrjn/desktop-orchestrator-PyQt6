"""Pure Windows-safe naming and output planning for PDF page export."""

from __future__ import annotations

import os
import json
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import PdfExportError
from app.domain.pdf_export_models import ImageOutputFormat, PdfDocumentInfo

_INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_REPEATED_UNDERSCORES = re.compile(r"_+")
_RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
_MAX_COMPONENT_LENGTH = 120
_SOURCE_MARKER_NAME = ".pdf-page-image-exporter-source.json"


def sanitize_pdf_stem(filename: str) -> str:
    """Return a meaningful Windows-safe filename component."""
    stem = Path(filename).stem
    value = unicodedata.normalize("NFC", stem)
    value = _INVALID_WINDOWS_CHARS.sub("_", value)
    value = "".join("_" if character.isspace() else character for character in value)
    value = _REPEATED_UNDERSCORES.sub("_", value).strip(" ._")
    if not value:
        value = "pdf"
    if value.upper() in _RESERVED_WINDOWS_NAMES:
        value = f"{value}_pdf"
    if len(value) > _MAX_COMPONENT_LENGTH:
        value = value[:_MAX_COMPONENT_LENGTH].rstrip(" ._") or "pdf"
    return value


def page_number_width(total_pages: int) -> int:
    if total_pages < 1:
        raise ValueError("total_pages must be at least one")
    return max(3, len(str(total_pages)))


def page_filename(
    sanitized_stem: str, page_number: int, total_pages: int,
    image_format: ImageOutputFormat = ImageOutputFormat.PNG,
) -> str:
    if page_number < 1 or page_number > total_pages:
        raise ValueError("page_number must be within the document page range")
    width = page_number_width(total_pages)
    return f"{sanitized_stem}_page_{page_number:0{width}d}{image_format.extension}"


def stitched_filename(
    sanitized_stem: str,
    image_format: ImageOutputFormat = ImageOutputFormat.PNG,
) -> str:
    if not sanitized_stem:
        raise ValueError("sanitized_stem must not be empty")
    return f"{sanitized_stem}_stitched{image_format.extension}"


def canonical_path_key(path: Path) -> str:
    """Return a deterministic, Windows-aware duplicate-selection key."""
    return os.path.normcase(os.path.abspath(str(path)))


def is_path_within(candidate: Path, parent: Path) -> bool:
    candidate_key = canonical_path_key(candidate)
    parent_key = canonical_path_key(parent)
    try:
        return os.path.commonpath((candidate_key, parent_key)) == parent_key
    except ValueError:
        return False


@dataclass(frozen=True, slots=True)
class PlannedPdfOutput:
    source: PdfDocumentInfo
    sanitized_stem: str
    output_directory: Path
    image_format: ImageOutputFormat = ImageOutputFormat.PNG

    def page_path(self, page_number: int, total_pages: int | None = None) -> Path:
        count = total_pages if total_pages is not None else self.source.page_count
        return self.output_directory / page_filename(
            self.sanitized_stem, page_number, count, self.image_format
        )

    def stitched_path(
        self, image_format: ImageOutputFormat | None = None,
    ) -> Path:
        return self.output_directory / stitched_filename(
            self.sanitized_stem, image_format or self.image_format
        )


class OutputPathPlanner:
    """Allocate deterministic, source-isolated output folders."""

    def plan(
        self,
        sources: tuple[PdfDocumentInfo, ...],
        destination: Path,
        policy: PdfExportOverwritePolicy,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
    ) -> tuple[PlannedPdfOutput, ...]:
        destination = Path(destination).resolve()
        allocated: set[str] = set()
        planned: list[PlannedPdfOutput] = []

        for source in sources:
            stem = sanitize_pdf_stem(source.path.name)
            suffix = 1
            while True:
                folder_name = stem if suffix == 1 else f"{stem}_{suffix}"
                output_directory = destination / folder_name
                key = canonical_path_key(output_directory)
                conflicts_in_batch = key in allocated
                conflicts_on_disk = policy == PdfExportOverwritePolicy.UNIQUE_FOLDER and output_directory.exists()
                belongs_to_other_source = _belongs_to_other_source(output_directory, source.path)
                if not conflicts_in_batch and not conflicts_on_disk and not belongs_to_other_source:
                    break
                suffix += 1

            if not is_path_within(output_directory, destination):
                raise PdfExportError(f"Unsafe output path escaped the destination: {output_directory}")
            allocated.add(canonical_path_key(output_directory))
            planned.append(
                PlannedPdfOutput(
                    source=source,
                    sanitized_stem=stem,
                    output_directory=output_directory,
                    image_format=image_format,
                )
            )

        return tuple(planned)

    def existing_page_outputs(
        self,
        plans: tuple[PlannedPdfOutput, ...],
    ) -> tuple[Path, ...]:
        existing: list[Path] = []
        for plan in plans:
            for page_number in range(1, plan.source.page_count + 1):
                path = plan.page_path(page_number)
                if path.exists():
                    existing.append(path)
        return tuple(existing)

    def existing_stitched_outputs(
        self,
        plans: tuple[PlannedPdfOutput, ...],
        image_format: ImageOutputFormat | None = None,
    ) -> tuple[Path, ...]:
        return tuple(
            plan.stitched_path(image_format)
            for plan in plans
            if plan.stitched_path(image_format).exists()
        )


def ensure_source_marker(output_directory: Path, source_pdf: Path) -> None:
    """Persist source ownership so later runs cannot mix same-named PDFs."""
    marker = output_directory / _SOURCE_MARKER_NAME
    expected_key = canonical_path_key(source_pdf)
    if marker.exists():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PdfExportError(f"Could not validate output-folder ownership: {marker}") from exc
        if payload.get("source_key") != expected_key:
            raise PdfExportError(
                f"Output folder belongs to another source PDF: {output_directory}"
            )
        return

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{_SOURCE_MARKER_NAME}-",
        suffix=".tmp",
        dir=output_directory,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(
                {"source_path": str(Path(source_pdf).resolve()), "source_key": expected_key},
                handle,
                ensure_ascii=False,
                indent=2,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, marker)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _belongs_to_other_source(output_directory: Path, source_pdf: Path) -> bool:
    marker = output_directory / _SOURCE_MARKER_NAME
    if not marker.exists():
        return False
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return payload.get("source_key") != canonical_path_key(source_pdf)
