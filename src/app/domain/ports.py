"""Ports used by the application and infrastructure layers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from .enums import DuplicateDetectionMode
from .models import (
    CopyJob,
    CopyPlan,
    CopyProgressEvent,
    CopyResult,
    DeleteJob,
    DeleteProgressEvent,
    DeleteResult,
    FolderDetails,
    ScanProgressEvent,
    ScanResult,
)
from .pdf_export_models import (
    BatchConversionResult,
    PdfDocumentInfo,
    RenderedPage,
    PngCompressionOptions,
    ImageOutputFormat,
    StitchingOptions,
    StitchingResult,
)
from .pdf_intelligence_models import (
    PdfDocumentAnalysis,
    PdfIntelligenceBatchResult,
)
from .jupyter_extractor_models import (
    BatchNotebookExtractionResult,
    NotebookAnalysis,
    NotebookSource,
)
from .presentation_export_models import (
    BackendInfo, PresentationOptions, PresentationToPdfResult,
)

EventCallback = Callable[[CopyProgressEvent], None]
DeleteEventCallback = Callable[[DeleteProgressEvent], None]
ScanEventCallback = Callable[[ScanProgressEvent], None]
CancellationCheck = Callable[[], bool]


class FileSystemGateway(Protocol):
    """Filesystem operations required by the application layer."""

    def exists(self, path: Path) -> bool:
        """Return True when the path exists."""

    def is_dir(self, path: Path) -> bool:
        """Return True when the path exists and is a directory."""

    def is_file(self, path: Path) -> bool:
        """Return True when the path exists and is a file."""

    def mkdir(self, path: Path) -> None:
        """Create a directory and any missing parents."""

    def resolve(self, path: Path) -> Path:
        """Resolve or normalize a path."""

    def nearest_existing_ancestor(self, path: Path) -> Path | None:
        """Return the closest existing parent path, if any."""

    def allocation_unit_size(self, path: Path) -> int | None:
        """Return the filesystem allocation unit size for the path volume, if available."""


class CopyExecutionEngine(Protocol):
    """Execution engine contract used by direct copy job use cases."""

    def execute(self, job: CopyJob, on_event: EventCallback) -> CopyResult:
        """Run the copy job and emit progress events."""

    def cancel(self) -> bool:
        """Request cancellation of the active execution."""

    def is_running(self) -> bool:
        """Return True if the engine is executing a job."""


class FolderInspectionService(Protocol):
    """Infrastructure contract for collecting folder metadata."""

    def inspect(self, root: Path, is_cancelled: CancellationCheck | None = None) -> FolderDetails:
        """Return aggregate details for an existing folder tree."""


class DeleteExecutionEngine(Protocol):
    """Execution engine contract used by delete job use cases."""

    def execute(self, job: DeleteJob, on_event: DeleteEventCallback) -> DeleteResult:
        """Run the delete job and emit progress events."""

    def cancel(self) -> bool:
        """Request cancellation of the active execution."""

    def is_running(self) -> bool:
        """Return True if the engine is executing a job."""


class DuplicateScanService(Protocol):
    """Infrastructure contract for staged duplicate detection."""

    def scan(
        self,
        job_id: str,
        source_root: Path,
        destination_root: Path,
        detection_mode: DuplicateDetectionMode,
        log_file: Path,
        on_event: ScanEventCallback,
        is_cancelled: CancellationCheck,
    ) -> ScanResult:
        """Scan source files against the destination tree and classify each source file."""


class SelectiveCopyExecutor(Protocol):
    """Infrastructure contract for reviewed per-file copy execution."""

    def execute(
        self,
        job_id: str,
        plan: CopyPlan,
        log_file: Path,
        on_event: EventCallback,
        is_cancelled: CancellationCheck,
    ) -> CopyResult:
        """Copy planned files while streaming progress events."""


class PdfDocumentSession(Protocol):
    """One open PDF document owned by the conversion thread."""

    @property
    def page_count(self) -> int:
        """Return the exact current document page count."""

    def render_page(self, zero_based_page_index: int, dpi: int) -> RenderedPage:
        """Render one complete page while honoring PDF rotation metadata."""

    def close(self) -> None:
        """Release the document and all native resources."""

    def __enter__(self) -> PdfDocumentSession:
        """Enter the deterministic document lifetime."""

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """Close the document."""


class PdfPageRenderer(Protocol):
    """PDF-library abstraction used by validation and conversion."""

    def get_document_info(self, pdf_path: Path) -> PdfDocumentInfo:
        """Validate and inspect a PDF without retaining a file handle."""

    def open_document(self, pdf_path: Path) -> PdfDocumentSession:
        """Open a PDF for incremental page rendering."""


class PageImageWriter(Protocol):
    """Persist a rendered page as a verified PNG."""

    def write_png(
        self, rendered_page: RenderedPage, destination: Path, *, overwrite: bool,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
        output_format: ImageOutputFormat | None = None,
    ) -> int:
        """Atomically write and verify a PNG, returning its byte size."""


class PageImageStitcherPort(Protocol):
    """Create an optional stitched PNG from ordered current-run page images."""

    def stitch_pages(
        self,
        page_image_paths: tuple[Path, ...],
        output_path: Path,
        options: StitchingOptions,
        overwrite_policy: object,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
        *,
        progress_callback: object | None = None,
        is_cancelled: CancellationCheck,
    ) -> StitchingResult:
        """Create and verify one stitched image without changing page results."""


class PdfConversionReportExporter(Protocol):
    """Persist a batch result in a user-shareable format."""

    def export_json(self, result: BatchConversionResult, destination: Path) -> Path:
        """Write a UTF-8 JSON report atomically."""


class PdfIntelligenceAnalyzer(Protocol):
    """Inspect one PDF and return a reconciled page-level ledger."""

    def analyze(
        self,
        source: Path,
        settings: object,
        *,
        is_cancelled: CancellationCheck,
        on_page: Callable[[object, int], None] | None = None,
    ) -> PdfDocumentAnalysis:
        """Analyze all accessible pages without writing extraction output."""


class PdfOcrExtractor(Protocol):
    """Optional local OCR capability."""

    def availability(self) -> tuple[bool, str | None]:
        """Return availability and a user-facing reason when unavailable."""

    def extract_text(self, rendered_page: object, languages: str) -> str:
        """Extract local OCR text from one rendered page."""


class PdfIntelligencePackageExporter(Protocol):
    """Write one page-incremental source-owned extraction package."""

    def extract(
        self,
        plan: object,
        analysis: PdfDocumentAnalysis,
        config: object,
        *,
        is_cancelled: CancellationCheck,
        on_phase: Callable[[str, int, int], None],
    ) -> tuple[PdfDocumentAnalysis, tuple[Path, ...], bool, tuple[str, ...]]:
        """Write and verify enabled package outputs."""


class PdfIntelligenceReportExporterPort(Protocol):
    """Persist a portable PDF Intelligence batch report."""

    def export(
        self, result: PdfIntelligenceBatchResult, destination: Path
    ) -> Path:
        """Atomically export a UTF-8 JSON report."""


class NotebookParserPort(Protocol):
    """Parse and validate one notebook without executing it."""

    def parse(self, path: Path) -> dict:
        """Return validated notebook content."""


class NotebookAnalyzerPort(Protocol):
    """Produce notebook- and cell-level analysis."""

    def analyze(
        self,
        source: NotebookSource,
        notebook: dict,
        config: object,
        *,
        is_cancelled: CancellationCheck,
        on_cell: Callable[[int, int], None],
    ) -> NotebookAnalysis:
        """Analyze every cell without executing notebook code."""


class NotebookMarkdownExporterPort(Protocol):
    """Write notebook Markdown and verified local assets."""

    def export(
        self,
        analysis: NotebookAnalysis,
        markdown_path: Path,
        assets_dir: Path,
        config: object,
        *,
        is_cancelled: CancellationCheck,
        on_cell: Callable[[int, int], None],
    ) -> tuple:
        """Return Markdown and reconciled cell/asset/chunk inputs."""


class NotebookReportExporterPort(Protocol):
    """Persist a portable notebook batch report."""

    def export(
        self, result: BatchNotebookExtractionResult, destination: Path
    ) -> Path:
        """Atomically export a UTF-8 JSON report."""


class PresentationToPdfConverterPort(Protocol):
    """Local presentation conversion backend."""

    def get_backend_info(self, configured_path: Path | None = None) -> BackendInfo:
        """Return availability and backend identity."""

    def convert_to_pdf(
        self, input_pptx: Path, output_dir: Path,
        options: PresentationOptions, *, is_cancelled: CancellationCheck,
    ) -> PresentationToPdfResult:
        """Convert one presentation without shell evaluation or network access."""
