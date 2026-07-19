"""Domain models for page-aware PDF intelligence extraction."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

from app.domain.enums import MessageLevel, PdfExportOverwritePolicy
from app.domain.pdf_export_models import PdfDocumentInfo


class PdfClassification(str, Enum):
    TEXT_BASED = "text_based"
    SCANNED = "scanned"
    MIXED = "mixed"
    IMAGE_HEAVY = "image_heavy"
    BLANK = "blank"
    ENCRYPTED = "encrypted"
    CORRUPTED = "corrupted"
    FAILED = "failed"


class PdfIntelligenceOperation(str, Enum):
    ANALYZE = "analyze"
    EXTRACT = "extract"


class VisualArchiveMode(str, Enum):
    DISABLED = "disabled"
    SCANNED_ONLY = "scanned_only"
    VISUALLY_COMPLEX = "visually_complex"
    ALL_PAGES = "all_pages"


class PdfIntelligenceStatus(str, Enum):
    READY = "Ready"
    ANALYZING = "Analyzing"
    EXTRACTING = "Extracting"
    COMPLETED = "Completed"
    COMPLETED_WITH_WARNINGS = "Completed with warnings"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class PdfIntelligencePhase(str, Enum):
    VALIDATING = "validating"
    ANALYZING = "analyzing"
    EXTRACTING_TEXT = "extracting_text"
    EXTRACTING_IMAGES = "extracting_images"
    RUNNING_OCR = "running_ocr"
    RENDERING_SCREENSHOT = "rendering_screenshot"
    WRITING_MARKDOWN = "writing_markdown"
    WRITING_JSON = "writing_json"
    COMPLETE = "complete"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ExtractedAsset:
    kind: str
    path: Path
    page_number: int
    sha256: str
    byte_size: int


@dataclass(frozen=True, slots=True)
class ExtractedTable:
    path: Path
    page_number: int
    row_count: int
    column_count: int


@dataclass(frozen=True, slots=True)
class PdfPageAnalysis:
    page_number: int
    width: float
    height: float
    rotation: int
    direct_text_char_count: int
    direct_word_count: int
    text_block_count: int
    image_count: int
    estimated_image_coverage_ratio: float
    has_large_full_page_image: bool
    has_extractable_text: bool
    classification: PdfClassification
    extraction_method: str = "none"
    ocr_used: bool = False
    screenshot_generated: bool = False
    extracted_images: tuple[ExtractedAsset, ...] = ()
    extracted_tables: tuple[ExtractedTable, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PdfDocumentAnalysis:
    source_pdf: Path
    source_pdf_sha256: str
    page_count: int
    classification: PdfClassification
    pages: tuple[PdfPageAnalysis, ...]
    title: str | None = None
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    def count(self, classification: PdfClassification) -> int:
        return sum(page.classification == classification for page in self.pages)

    @property
    def page_ledger_complete(self) -> bool:
        return [page.page_number for page in self.pages] == list(range(1, self.page_count + 1))


@dataclass(frozen=True, slots=True)
class ChunkRecord:
    chunk_id: str
    document_id: str
    source_pdf: str
    source_pdf_sha256: str
    page_number_start: int
    page_number_end: int
    section_title: str | None
    chunk_index: int
    text: str
    character_count: int
    extraction_method: str
    page_classification: str
    assets: tuple[str, ...] = ()
    tables: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    created_at: str = ""


@dataclass(frozen=True, slots=True)
class PdfIntelligenceRequest:
    sources: tuple[PdfDocumentInfo, ...]
    destination: Path | None
    config: object
    operation: PdfIntelligenceOperation
    overwrite_policy: PdfExportOverwritePolicy = PdfExportOverwritePolicy.UNIQUE_FOLDER


@dataclass(frozen=True, slots=True)
class PdfIntelligenceDocumentResult:
    source_pdf: Path
    status: PdfIntelligenceStatus
    analysis: PdfDocumentAnalysis | None
    output_directory: Path | None
    generated_files: tuple[Path, ...] = ()
    ocr_available: bool = False
    ocr_used: bool = False
    started_at: datetime = field(default_factory=lambda: datetime.now().astimezone())
    completed_at: datetime = field(default_factory=lambda: datetime.now().astimezone())
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PdfIntelligenceBatchResult:
    job_id: str
    operation: PdfIntelligenceOperation
    status: PdfIntelligenceStatus
    documents: tuple[PdfIntelligenceDocumentResult, ...]
    started_at: datetime
    completed_at: datetime
    log_file: Path
    cancelled: bool = False
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def total_pages(self) -> int:
        return sum(item.analysis.page_count for item in self.documents if item.analysis)

    @property
    def failed_pages(self) -> int:
        return sum(
            item.analysis.count(PdfClassification.FAILED)
            for item in self.documents
            if item.analysis
        )


@dataclass(frozen=True, slots=True)
class PdfIntelligenceProgress:
    phase: PdfIntelligencePhase
    level: MessageLevel
    activity: str
    current_pdf: Path | None = None
    current_pdf_index: int = 0
    total_pdfs: int = 0
    current_page: int = 0
    current_pdf_pages: int = 0
    processed_pages: int = 0
    total_pages: int = 0
    text_pages: int = 0
    ocr_pages: int = 0
    screenshot_pages: int = 0
    failed_pages: int = 0
    completed_work_units: int = 0
    total_work_units: int = 0

    @property
    def overall_percent(self) -> int:
        if self.total_work_units > 0:
            return max(
                0,
                min(100, int(self.completed_work_units * 100 / self.total_work_units)),
            )
        if self.total_pages <= 0:
            return 0
        return max(0, min(100, int(self.processed_pages * 100 / self.total_pages)))

    @property
    def file_percent(self) -> int:
        if self.current_pdf_pages <= 0:
            return 0
        return max(0, min(100, int(self.current_page * 100 / self.current_pdf_pages)))
