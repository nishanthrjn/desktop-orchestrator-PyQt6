"""Domain models for the PDF-to-Markdown conversion and merge feature."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .enums import JobStatus, MessageLevel


@dataclass(frozen=True, slots=True)
class ImageAsset:
    """An image extracted from a PDF page."""

    source_path: Path
    relative_output_path: str
    alt_text: str = ""
    image_bytes: bytes = b""


@dataclass(frozen=True, slots=True)
class ExtractionDocument:
    """Structured content produced by extracting one PDF file."""

    markdown_text: str
    images: tuple[ImageAsset, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PdfConversionResult:
    """Result of converting one PDF file to Markdown."""

    source_pdf: Path
    output_md: Path | None
    succeeded: bool
    error: str | None = None
    image_count: int = 0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ConversionSummary:
    """Aggregate outcome for a batch of PDF conversions."""

    total_pdfs: int
    converted: int
    failed: int
    total_images: int
    output_directory: Path
    merge_result: MergeResult | None = None


@dataclass(frozen=True, slots=True)
class MergeResult:
    """Outcome of merging multiple Markdown files into one."""

    output_file: Path
    input_count: int
    skipped_empty_count: int = 0
    copied_assets: int = 0
    missing_assets: int = 0
    warnings: tuple[str, ...] = ()
    succeeded: bool = True


@dataclass(frozen=True, slots=True)
class Pdf2MdProgressEvent:
    """Progress event emitted during PDF conversion or Markdown merge operations."""

    status: JobStatus
    level: MessageLevel
    message: str
    percent: int | None = None
    current_item: str | None = None
