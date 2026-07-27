"""Domain models for exporting every PDF page as a PNG image."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

from .enums import (
    MessageLevel,
    PdfBatchStatus,
    PdfExportOverwritePolicy,
    PdfFileStatus,
    PdfPageStatus,
    StitchingStatus,
)


class ImageOutputFormat(str, Enum):
    """Supported lossless page-image formats."""

    PNG = "PNG"
    WEBP_LOSSLESS = "WebP Lossless"

    @property
    def extension(self) -> str:
        return ".png" if self is ImageOutputFormat.PNG else ".webp"

    @property
    def pillow_format(self) -> str:
        return "PNG" if self is ImageOutputFormat.PNG else "WEBP"


@dataclass(frozen=True, slots=True)
class PdfDocumentInfo:
    """Validated metadata captured from a source PDF."""

    path: Path
    page_count: int
    file_size: int
    modified_ns: int


@dataclass(frozen=True, slots=True)
class RenderedPage:
    """One renderer-owned bitmap plus lightweight metadata.

    ``payload`` is intentionally opaque so the domain and UI never depend on
    the selected PDF library. It must be released immediately after writing.
    """

    page_number: int
    width: int
    height: int
    payload: object = field(repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class PngCompressionOptions:
    """Lossless PNG encoding settings shared by page and stitched outputs."""

    enabled: bool = False
    compression_level: int = 9

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise ValueError("PNG compression enabled must be a boolean.")
        if type(self.compression_level) is not int or not 0 <= self.compression_level <= 9:
            raise ValueError("PNG compression level must be between 0 and 9.")


@dataclass(frozen=True, slots=True)
class PageConversionResult:
    """Terminal outcome for one expected one-based page number."""

    pdf_path: Path
    page_number: int
    status: PdfPageStatus
    output_path: Path | None = None
    byte_size: int = 0
    error_type: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class StitchingOptions:
    """Safe settings for vertical post-processing."""

    enabled: bool = False
    page_spacing_px: int = 20
    normalize_page_widths: bool = True
    background_rgb: tuple[int, int, int] = (255, 255, 255)
    warn_pixel_threshold: int = 200_000_000
    max_pixel_threshold: int = 400_000_000
    stitched_image_format: ImageOutputFormat | None = None

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool or type(self.normalize_page_widths) is not bool:
            raise ValueError("Stitching flags must be booleans.")
        if type(self.page_spacing_px) is not int or not 0 <= self.page_spacing_px <= 1000:
            raise ValueError("Page spacing must be between 0 and 1000 pixels.")
        if (
            self.stitched_image_format is not None
            and not isinstance(self.stitched_image_format, ImageOutputFormat)
        ):
            raise ValueError("Stitched image format is invalid.")
        if (
            type(self.warn_pixel_threshold) is not int
            or type(self.max_pixel_threshold) is not int
            or self.warn_pixel_threshold <= 0
            or self.max_pixel_threshold < self.warn_pixel_threshold
        ):
            raise ValueError("Stitching pixel thresholds are invalid.")
        if (
            len(self.background_rgb) != 3
            or any(type(value) is not int or not 0 <= value <= 255 for value in self.background_rgb)
        ):
            raise ValueError("Stitching background must be an RGB tuple.")

    def resolved_image_format(
        self, page_image_format: ImageOutputFormat,
    ) -> ImageOutputFormat:
        return self.stitched_image_format or page_image_format


@dataclass(frozen=True, slots=True)
class StitchingResult:
    """Post-processing result kept separate from the page ledger."""

    enabled: bool
    status: StitchingStatus
    output_path: Path | None = None
    width: int = 0
    height: int = 0
    file_size_bytes: int = 0
    estimated_pixel_count: int = 0
    estimated_memory_bytes: int = 0
    page_spacing_px: int = 20
    normalized_page_widths: bool = True
    warnings: tuple[str, ...] = ()
    error_message: str | None = None


def stitching_not_requested() -> StitchingResult:
    return StitchingResult(False, StitchingStatus.NOT_REQUESTED)


@dataclass(frozen=True, slots=True)
class PdfConversionRequest:
    """Immutable settings and validated inputs for one export batch."""

    sources: tuple[PdfDocumentInfo, ...]
    destination: Path
    dpi: int
    selected_overwrite_policy: PdfExportOverwritePolicy
    effective_overwrite_policy: PdfExportOverwritePolicy
    stitching: StitchingOptions = field(default_factory=StitchingOptions)
    compression: PngCompressionOptions = field(default_factory=PngCompressionOptions)
    image_format: ImageOutputFormat = ImageOutputFormat.PNG

    def __post_init__(self) -> None:
        if not isinstance(self.image_format, ImageOutputFormat):
            raise ValueError("Image output format is invalid.")


@dataclass(frozen=True, slots=True)
class PdfConversionResult:
    """Reconciled outcome for a single source PDF."""

    source_pdf: Path
    output_directory: Path | None
    validated_page_count: int
    declared_page_count: int
    status: PdfFileStatus
    page_results: tuple[PageConversionResult, ...]
    started_at: datetime
    ended_at: datetime
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    stitching: StitchingResult = field(default_factory=stitching_not_requested)

    @property
    def successful_pages(self) -> int:
        return sum(item.status == PdfPageStatus.SUCCESS for item in self.page_results)

    @property
    def skipped_pages(self) -> int:
        return sum(item.status == PdfPageStatus.SKIPPED for item in self.page_results)

    @property
    def failed_pages(self) -> int:
        return sum(item.status == PdfPageStatus.FAILED for item in self.page_results)

    @property
    def cancelled_pages(self) -> int:
        return sum(item.status == PdfPageStatus.CANCELLED for item in self.page_results)

    @property
    def output_files_created_during_run(self) -> tuple[Path, ...]:
        return tuple(
            item.output_path
            for item in self.page_results
            if item.status == PdfPageStatus.SUCCESS and item.output_path is not None
        )

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, (self.ended_at - self.started_at).total_seconds())

    @property
    def has_complete_page_ledger(self) -> bool:
        expected = set(range(1, self.declared_page_count + 1))
        actual = [item.page_number for item in self.page_results]
        return len(actual) == len(set(actual)) and set(actual) == expected

    @property
    def is_fully_successful(self) -> bool:
        return (
            self.status == PdfFileStatus.COMPLETED
            and self.has_complete_page_ledger
            and self.successful_pages == self.declared_page_count
            and self.skipped_pages == 0
            and self.failed_pages == 0
            and self.cancelled_pages == 0
        )


@dataclass(frozen=True, slots=True)
class BatchConversionResult:
    """Aggregate result and durable report payload for one batch."""

    job_id: str
    status: PdfBatchStatus
    request: PdfConversionRequest
    pdf_results: tuple[PdfConversionResult, ...]
    started_at: datetime
    ended_at: datetime
    log_file: Path
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def total_pdfs(self) -> int:
        return len(self.pdf_results)

    @property
    def total_declared_pages(self) -> int:
        return sum(item.declared_page_count for item in self.pdf_results)

    @property
    def successful_pages(self) -> int:
        return sum(item.successful_pages for item in self.pdf_results)

    @property
    def skipped_pages(self) -> int:
        return sum(item.skipped_pages for item in self.pdf_results)

    @property
    def failed_pages(self) -> int:
        return sum(item.failed_pages for item in self.pdf_results)

    @property
    def cancelled_pages(self) -> int:
        return sum(item.cancelled_pages for item in self.pdf_results)

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, (self.ended_at - self.started_at).total_seconds())


@dataclass(frozen=True, slots=True)
class PdfExportProgress:
    """Small progress event safe to send through queued Qt signals."""

    level: MessageLevel
    activity: str
    current_pdf: Path | None = None
    current_pdf_index: int = 0
    total_pdfs: int = 0
    current_page: int = 0
    current_pdf_pages: int = 0
    processed_pages: int = 0
    total_pages: int = 0
    completed_pdfs: int = 0
    successful_pages: int = 0
    skipped_pages: int = 0
    failed_pages: int = 0
    current_pdf_successful_pages: int = 0
    current_pdf_skipped_pages: int = 0
    current_pdf_failed_pages: int = 0
    elapsed_seconds: float = 0.0
    file_status: PdfFileStatus | None = None

    @property
    def overall_percent(self) -> int:
        if self.total_pages <= 0:
            return 0
        return min(100, max(0, round(self.processed_pages * 100 / self.total_pages)))

    @property
    def file_percent(self) -> int:
        if self.current_pdf_pages <= 0:
            return 0
        return min(100, max(0, round(self.current_page * 100 / self.current_pdf_pages)))


@dataclass(frozen=True, slots=True)
class PdfValidationResult:
    """Validation result used by the selection worker and table model."""

    path: Path
    is_valid: bool
    info: PdfDocumentInfo | None = None
    message: str = ""
