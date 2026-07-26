"""Typed models for local PowerPoint-to-PDF/image conversion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

from app.domain.enums import PdfExportOverwritePolicy
from app.domain.pdf_export_models import (
    ImageOutputFormat, PdfConversionResult, StitchingOptions,
)


class PresentationStatus(str, Enum):
    PENDING = "Pending"
    CONVERTING_PDF = "Converting to PDF"
    EXPORTING_IMAGES = "Exporting images"
    COMPLETED = "Completed"
    COMPLETED_WITH_WARNINGS = "Completed with warnings"
    COMPLETED_WITH_SKIPPED_IMAGES = "Completed with skipped images"
    PDF_CREATED_IMAGE_EXPORT_FAILED = "PDF created, image export failed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class PresentationStage(str, Enum):
    VALIDATING = "validating"
    CONVERTING_PDF = "converting_pdf"
    DETECTING_PAGES = "detecting_pages"
    EXPORTING_IMAGES = "exporting_images"
    WRITING_REPORT = "writing_report"
    COMPLETE = "complete"


@dataclass(frozen=True, slots=True)
class BackendInfo:
    available: bool
    name: str = "LibreOffice"
    executable: Path | None = None
    version: str | None = None
    message: str = ""


@dataclass(frozen=True, slots=True)
class PresentationSource:
    path: Path
    file_size: int
    modified_ns: int
    slide_count: int | None = None


@dataclass(frozen=True, slots=True)
class PresentationOptions:
    dpi: int = 200
    selected_overwrite_policy: PdfExportOverwritePolicy = PdfExportOverwritePolicy.UNIQUE_FOLDER
    effective_overwrite_policy: PdfExportOverwritePolicy = PdfExportOverwritePolicy.UNIQUE_FOLDER
    keep_generated_pdf: bool = True
    create_stitched_image: bool = False
    soffice_path: Path | None = None
    timeout_seconds: int = 300
    compress_images: bool = False
    image_format: ImageOutputFormat = ImageOutputFormat.PNG


@dataclass(frozen=True, slots=True)
class PresentationRequest:
    sources: tuple[PresentationSource, ...]
    destination: Path
    options: PresentationOptions


@dataclass(frozen=True, slots=True)
class PresentationToPdfResult:
    success: bool
    pdf_path: Path | None = None
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    cancelled: bool = False
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class PresentationResult:
    source: Path
    status: PresentationStatus
    output_directory: Path | None = None
    generated_pdf_path: Path | None = None
    detected_slide_count: int | None = None
    pdf_page_count: int = 0
    pdf_result: PdfConversionResult | None = None
    report_path: Path | None = None
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def successful_images(self) -> int:
        return self.pdf_result.successful_pages if self.pdf_result else 0

    @property
    def skipped_images(self) -> int:
        return self.pdf_result.skipped_pages if self.pdf_result else 0

    @property
    def failed_images(self) -> int:
        return self.pdf_result.failed_pages if self.pdf_result else 0


@dataclass(frozen=True, slots=True)
class PresentationProgress:
    stage: PresentationStage
    activity: str
    current_source: Path | None
    current_index: int
    total_presentations: int
    overall_percent: int
    current_page: int = 0
    total_pages: int = 0
    successful_images: int = 0
    skipped_images: int = 0
    failed_images: int = 0
    elapsed_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class PresentationBatchResult:
    job_id: str
    backend: BackendInfo
    request: PresentationRequest
    results: tuple[PresentationResult, ...]
    started_at: datetime
    ended_at: datetime
    log_file: Path
    report_path: Path | None = None
    cancelled: bool = False

    @property
    def successful_presentations(self) -> int:
        return sum(item.status == PresentationStatus.COMPLETED for item in self.results)

    @property
    def warning_presentations(self) -> int:
        warning_statuses = {
            PresentationStatus.COMPLETED_WITH_WARNINGS,
            PresentationStatus.COMPLETED_WITH_SKIPPED_IMAGES,
        }
        return sum(item.status in warning_statuses for item in self.results)

    @property
    def failed_presentations(self) -> int:
        failed_statuses = {
            PresentationStatus.FAILED,
            PresentationStatus.PDF_CREATED_IMAGE_EXPORT_FAILED,
        }
        return sum(item.status in failed_statuses for item in self.results)
