"""Typed models for local, non-executing Jupyter notebook extraction."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class NotebookOperation(str, Enum):
    ANALYZE = "analyze"
    EXTRACT = "extract"


class NotebookStatus(str, Enum):
    PENDING = "pending"
    VALID = "valid"
    ANALYZING = "analyzing"
    EXTRACTING = "extracting"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"


class NotebookPhase(str, Enum):
    VALIDATING = "validating"
    ANALYZING = "analyzing"
    EXTRACTING_MARKDOWN = "extracting_markdown"
    EXTRACTING_ASSETS = "extracting_assets"
    WRITING_METADATA = "writing_metadata"
    WRITING_JSONL = "writing_jsonl"
    WRITING_COMBINED_MARKDOWN = "writing_combined_markdown"
    COMPLETE = "complete"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class NotebookSource:
    path: Path
    file_size: int
    modified_ns: int


@dataclass(frozen=True, slots=True)
class NotebookCellAnalysis:
    cell_index: int
    cell_type: str
    source: str
    source_char_count: int
    output_count: int = 0
    image_output_count: int = 0
    unsupported_output_types: tuple[str, ...] = ()
    hidden: bool = False
    empty: bool = False
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NotebookAnalysis:
    notebook_id: str
    source: NotebookSource
    source_sha256: str
    title: str
    language: str
    cells: tuple[NotebookCellAnalysis, ...]
    markdown_cell_count: int
    code_cell_count: int
    raw_cell_count: int
    output_cell_count: int
    image_output_count: int
    unsupported_output_types: tuple[str, ...] = ()
    large_notebook: bool = False
    raw_notebook: object | None = field(default=None, repr=False, compare=False)
    warnings: tuple[str, ...] = ()

    @property
    def cell_count(self) -> int:
        return len(self.cells)


@dataclass(frozen=True, slots=True)
class NotebookAsset:
    path: Path
    media_type: str
    cell_index: int
    output_index: int
    byte_count: int


@dataclass(frozen=True, slots=True)
class NotebookCellResult:
    cell_index: int
    cell_type: str
    source_char_count: int
    has_outputs: bool
    output_count: int
    extracted_images: tuple[str, ...] = ()
    included_in_markdown: bool = False
    status: str = "skipped"
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NotebookChunk:
    chunk_id: str
    notebook_id: str
    source_notebook: str
    source_sha256: str
    notebook_title: str
    cell_index_start: int
    cell_index_end: int
    chunk_index: int
    section_title: str | None
    text: str
    character_count: int
    token_estimate: int
    content_types: tuple[str, ...]
    assets: tuple[str, ...]
    warnings: tuple[str, ...]
    created_at: str


@dataclass(frozen=True, slots=True)
class NotebookDocumentResult:
    source: Path
    status: NotebookStatus
    analysis: NotebookAnalysis | None = None
    markdown_path: Path | None = None
    assets: tuple[NotebookAsset, ...] = ()
    cells: tuple[NotebookCellResult, ...] = ()
    chunks: tuple[NotebookChunk, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NotebookExtractionRequest:
    sources: tuple[NotebookSource, ...]
    destination: Path | None
    config: object
    operation: NotebookOperation


@dataclass(frozen=True, slots=True)
class NotebookProgress:
    phase: NotebookPhase
    activity: str
    overall_percent: int
    notebook_percent: int
    current_notebook: str | None = None
    current_cell: int = 0
    total_cells: int = 0
    completed_notebooks: int = 0
    total_notebooks: int = 0


@dataclass(frozen=True, slots=True)
class BatchNotebookExtractionResult:
    job_id: str
    status: NotebookStatus
    operation: NotebookOperation
    started_at: str
    completed_at: str
    output_folder: Path | None
    log_file: Path
    notebooks: tuple[NotebookDocumentResult, ...]
    combined_markdown_path: Path | None = None
    metadata_path: Path | None = None
    chunks_path: Path | None = None
    report_path: Path | None = None
    cancelled: bool = False
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def total_cells(self) -> int:
        return sum(item.analysis.cell_count for item in self.notebooks if item.analysis)

