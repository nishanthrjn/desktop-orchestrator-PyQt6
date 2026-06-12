"""PDF-to-Markdown conversion pipeline.

Discovers PDF files, extracts content via the configured extractor, writes
per-PDF Markdown files, saves assets, and optionally triggers the merger.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from app.application.services.pdf2md_config import Pdf2MdConfig
from app.domain.enums import JobStatus, MessageLevel
from app.domain.pdf2md_models import (
    ConversionSummary,
    ExtractionDocument,
    MergeResult,
    Pdf2MdProgressEvent,
    PdfConversionResult,
)
from app.infrastructure.pdf2md.discovery import discover_pdfs
from app.infrastructure.pdf2md.extractors.base import BaseExtractor, get_extractor
from app.infrastructure.pdf2md.merger import MarkdownMerger

_ProgressCallback = Callable[[Pdf2MdProgressEvent], None]


def _emit(
    on_event: _ProgressCallback | None,
    message: str,
    level: MessageLevel = MessageLevel.INFO,
    percent: int | None = None,
    current_item: str | None = None,
) -> None:
    if on_event is not None:
        on_event(
            Pdf2MdProgressEvent(
                status=JobStatus.RUNNING,
                level=level,
                message=message,
                percent=percent,
                current_item=current_item,
            )
        )


class PdfConverter:
    """Convert one or many PDF files to Markdown, with optional merge step."""

    def __init__(
        self,
        merger: MarkdownMerger | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._merger = merger or MarkdownMerger()
        self._logger = logger or logging.getLogger(__name__)

    def convert(
        self,
        input_path: Path,
        output_dir: Path,
        config: Pdf2MdConfig,
        *,
        recursive: bool = True,
        do_merge: bool = False,
        on_event: _ProgressCallback | None = None,
    ) -> ConversionSummary:
        """Convert PDFs from `input_path` to Markdown files in `output_dir`.

        If `do_merge` is True (or `config.merge.enable` is True), runs the
        merger after all conversions and optionally deletes individual files.
        """
        effective_merge = do_merge or config.merge.enable

        pdfs = discover_pdfs(input_path, recursive=recursive)
        _emit(on_event, f"Discovered {len(pdfs)} PDF file(s).", percent=0)

        if not pdfs:
            _emit(on_event, "No PDF files found.", MessageLevel.WARNING)
            return ConversionSummary(
                total_pdfs=0,
                converted=0,
                failed=0,
                total_images=0,
                output_directory=output_dir,
            )

        try:
            extractor = get_extractor(config.engine)
        except (ValueError, RuntimeError) as exc:
            _emit(on_event, str(exc), MessageLevel.ERROR)
            raise

        output_dir.mkdir(parents=True, exist_ok=True)
        results: list[PdfConversionResult] = []

        for index, pdf in enumerate(pdfs):
            percent = int(100 * index / len(pdfs))
            _emit(
                on_event,
                f"Converting {pdf.name} ({index + 1}/{len(pdfs)})",
                percent=percent,
                current_item=pdf.name,
            )
            result = self._convert_one(pdf, input_path, output_dir, config, extractor)
            results.append(result)
            if not result.succeeded:
                self._logger.error("Failed: %s — %s", pdf.name, result.error)
                _emit(on_event, f"Failed: {pdf.name} — {result.error}", MessageLevel.ERROR)
            else:
                _emit(on_event, f"Converted: {pdf.name}", current_item=pdf.name)

        converted = sum(1 for r in results if r.succeeded)
        failed = sum(1 for r in results if not r.succeeded)
        total_images = sum(r.image_count for r in results)

        _emit(
            on_event,
            f"Conversion complete: {converted} succeeded, {failed} failed.",
            percent=95,
        )

        merge_result: MergeResult | None = None
        if effective_merge:
            merge_result = self._run_merge(output_dir, config, results, on_event)

        _emit(on_event, "Done.", percent=100)
        return ConversionSummary(
            total_pdfs=len(pdfs),
            converted=converted,
            failed=failed,
            total_images=total_images,
            output_directory=output_dir,
            merge_result=merge_result,
        )

    def _convert_one(
        self,
        pdf: Path,
        input_root: Path,
        output_dir: Path,
        config: Pdf2MdConfig,
        extractor: BaseExtractor,
    ) -> PdfConversionResult:
        """Convert a single PDF; return PdfConversionResult (never raises)."""
        try:
            rel = _relative_to(pdf, input_root)
            output_md = output_dir / rel.with_suffix(".md")
            output_md.parent.mkdir(parents=True, exist_ok=True)
            assets_dir = output_md.parent / config.output.assets_dir

            doc: ExtractionDocument = extractor.extract(pdf, config)

            _save_assets(doc, assets_dir, pdf, config)
            _write_atomic(output_md, doc.markdown_text)

            return PdfConversionResult(
                source_pdf=pdf,
                output_md=output_md,
                succeeded=True,
                image_count=len(doc.images),
                warnings=doc.warnings,
            )
        except Exception as exc:
            self._logger.exception("Error converting %s", pdf)
            return PdfConversionResult(
                source_pdf=pdf,
                output_md=None,
                succeeded=False,
                error=str(exc),
            )

    def _run_merge(
        self,
        output_dir: Path,
        config: Pdf2MdConfig,
        results: list[PdfConversionResult],
        on_event: _ProgressCallback | None,
    ) -> MergeResult | None:
        merge_cfg = config.merge
        output_file = output_dir / merge_cfg.output_filename
        _emit(on_event, f"Starting merge → {output_file.name}", percent=96)

        try:
            merge_result = self._merger.merge(output_dir, output_file, merge_cfg, on_event)
        except Exception as exc:
            self._logger.error("Merge failed: %s", exc)
            _emit(on_event, f"Merge failed: {exc}", MessageLevel.ERROR)
            return None

        if merge_result.succeeded and not merge_cfg.keep_individual:
            self._delete_individual_files(results, output_file)

        return merge_result

    def _delete_individual_files(
        self,
        results: list[PdfConversionResult],
        combined_output: Path,
    ) -> None:
        resolved_combined = combined_output.resolve()
        for r in results:
            if r.output_md is None:
                continue
            if r.output_md.resolve() == resolved_combined:
                continue
            try:
                r.output_md.unlink(missing_ok=True)
                self._logger.info("Removed individual file: %s", r.output_md.name)
            except OSError as exc:
                self._logger.warning("Could not remove %s: %s", r.output_md, exc)


def _relative_to(pdf: Path, root: Path) -> Path:
    """Return `pdf` relative to `root` if possible, else return pdf.name."""
    if root.is_file():
        return Path(pdf.name)
    try:
        return pdf.relative_to(root)
    except ValueError:
        return Path(pdf.name)


def _save_assets(
    doc: ExtractionDocument,
    assets_dir: Path,
    pdf_path: Path,
    config: Pdf2MdConfig,
) -> None:
    """Write image assets extracted by the extractor to `assets_dir`."""
    if not doc.images:
        return

    import fitz  # type: ignore[import-not-found]

    try:
        fitz_doc = fitz.open(str(pdf_path))
    except Exception:
        return

    assets_dir.mkdir(parents=True, exist_ok=True)
    xref_index = 0
    for asset in doc.images:
        dest = assets_dir / Path(asset.relative_output_path).name
        if dest.exists():
            xref_index += 1
            continue
        try:
            xref = fitz_doc.get_page_images(xref_index // max(1, len(doc.images)))[0][0]
            pix = fitz.Pixmap(fitz_doc, xref)
            if pix.n > 4:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            pix.save(str(dest))
        except Exception:
            pass
        xref_index += 1

    try:
        fitz_doc.close()
    except Exception:
        pass


def _write_atomic(dest: Path, content: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_str = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
    tmp_path = Path(tmp_str)
    try:
        with open(tmp_fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        tmp_path.replace(dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
