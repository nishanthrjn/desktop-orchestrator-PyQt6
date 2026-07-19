"""Incremental PDF Intelligence package extraction and export."""

from __future__ import annotations

import csv
import hashlib
import io
import logging
from dataclasses import asdict, replace
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from app.application.services.pdf_intelligence_chunker import build_chunks
from app.application.services.pdf_intelligence_config import PdfIntelligenceConfig
from app.application.services.pdf_intelligence_output_planner import PlannedIntelligenceOutput
from app.domain.pdf_export_models import RenderedPage
from app.domain.pdf_intelligence_models import (
    ExtractedAsset,
    ExtractedTable,
    PdfClassification,
    PdfDocumentAnalysis,
    PdfPageAnalysis,
    VisualArchiveMode,
)
from app.domain.ports import PageImageWriter, PdfOcrExtractor, PdfPageRenderer
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter, sha256_file
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.pdf2md.extractors.pymupdf_extractor import page_text_to_markdown


class PdfIntelligencePackageWriter:
    def __init__(
        self,
        *,
        renderer: PdfPageRenderer,
        image_writer: PageImageWriter,
        atomic_writer: AtomicFileWriter,
        ocr: PdfOcrExtractor,
        log_writer: OperationLogWriter,
        logger: logging.Logger,
    ) -> None:
        self._renderer = renderer
        self._image_writer = image_writer
        self._atomic = atomic_writer
        self._ocr = ocr
        self._log_writer = log_writer
        self._logger = logger

    def extract(
        self,
        plan: PlannedIntelligenceOutput,
        analysis: PdfDocumentAnalysis,
        config: PdfIntelligenceConfig,
        *,
        is_cancelled: object,
        on_phase: object,
    ) -> tuple[PdfDocumentAnalysis, tuple[Path, ...], bool, tuple[str, ...]]:
        import pymupdf

        root = plan.output_directory
        images_dir = root / "assets" / "images"
        pages_dir = root / "assets" / "pages"
        tables_dir = root / "assets" / "tables"
        package_log = root / "logs" / "extraction.log"
        generated: list[Path] = []
        extraction_started = datetime.now(timezone.utc)
        warnings: list[str] = list(analysis.warnings)
        page_texts: list[str] = []
        updated_pages: list[PdfPageAnalysis] = []
        seen_image_hashes: set[str] = set()
        ocr_available, ocr_reason = self._ocr.availability()
        ocr_used_any = False
        if sha256_file(plan.source.path) != analysis.source_pdf_sha256:
            raise RuntimeError(
                "Source PDF changed after analysis; run analysis again before extraction."
            )

        document = pymupdf.open(str(plan.source.path))
        render_session = None
        try:
            if document.needs_pass or document.is_encrypted:
                raise RuntimeError("The PDF became encrypted before extraction.")
            if document.page_count != analysis.page_count:
                raise RuntimeError(
                    f"Page count changed after analysis: {analysis.page_count} -> {document.page_count}."
                )
            if config.screenshots.enabled or config.ocr.enabled:
                try:
                    render_session = self._renderer.open_document(plan.source.path)
                    if render_session.page_count != analysis.page_count:
                        raise RuntimeError("Renderer page count does not match analysis.")
                except Exception as exc:
                    render_session = None
                    warnings.append(f"Visual rendering unavailable: {exc}")

            for page_index, page_analysis in enumerate(analysis.pages):
                if is_cancelled():
                    partial_analysis = replace(
                        analysis,
                        pages=tuple(updated_pages)
                        + analysis.pages[len(updated_pages) :],
                        warnings=tuple(warnings)
                        + ("Extraction was cancelled; remaining pages were not extracted.",),
                    )
                    report_path = root / "extraction_report.json"
                    payload = _document_report(
                        partial_analysis,
                        tuple(generated) + (report_path,),
                        ocr_available,
                        ocr_used_any,
                        extraction_started,
                        datetime.now(timezone.utc),
                    )
                    payload["cancelled"] = True
                    payload["status"] = "cancelled"
                    self._atomic.write_json(report_path, payload)
                    raise ExtractionCancelled("PDF extraction was cancelled.")
                page_number = page_index + 1
                page = document[page_index]
                on_phase("extracting_text", page_number, analysis.page_count)
                if not config.extraction.direct_text:
                    text = ""
                elif config.extraction.detect_headings:
                    text = page_text_to_markdown(page).strip()
                else:
                    text = str(page.get_text("text") or "").strip()
                had_direct_text = bool(text)
                assets: list[ExtractedAsset] = []
                tables: list[ExtractedTable] = []
                page_warnings = list(page_analysis.warnings)
                page_errors = list(page_analysis.errors)

                if config.output.extracted_images and config.extraction.extract_images:
                    on_phase("extracting_images", page_number, analysis.page_count)
                    new_assets, new_warnings = self._extract_images(
                        document,
                        page,
                        page_number,
                        images_dir,
                        seen_image_hashes,
                    )
                    assets.extend(new_assets)
                    generated.extend(asset.path for asset in new_assets)
                    page_warnings.extend(new_warnings)

                if config.output.csv_tables and config.extraction.extract_tables:
                    new_tables, new_warnings = self._extract_tables(
                        page, page_number, tables_dir
                    )
                    tables.extend(new_tables)
                    generated.extend(table.path for table in new_tables)
                    page_warnings.extend(new_warnings)

                needs_ocr = config.ocr.enabled and (
                    config.ocr.force_ocr
                    or (
                        page_analysis.classification == PdfClassification.SCANNED
                        and config.ocr.use_ocr_for_scanned_pages
                    )
                    or (
                        page_analysis.classification == PdfClassification.MIXED
                        and config.ocr.use_ocr_for_mixed_pages
                    )
                    or (
                        page_analysis.classification
                        == PdfClassification.IMAGE_HEAVY
                        and page_analysis.image_count > 0
                        and page_analysis.direct_text_char_count
                        < max(
                            10,
                            config.classification.min_text_chars_for_text_page // 4,
                        )
                    )
                )
                needs_screenshot = config.screenshots.enabled and should_render_screenshot(
                    page_analysis.classification, config.screenshots.mode
                )
                rendered: RenderedPage | None = None
                ocr_used = False
                screenshot_generated = False
                try:
                    rendered_pixels = int(
                        page_analysis.width
                        * config.screenshots.dpi
                        / 72.0
                        * page_analysis.height
                        * config.screenshots.dpi
                        / 72.0
                    )
                    if (
                        (needs_ocr or needs_screenshot)
                        and rendered_pixels > config.safety.max_page_pixels
                    ):
                        page_warnings.append(
                            f"Page render skipped because {rendered_pixels:,} pixels exceeds "
                            f"the configured {config.safety.max_page_pixels:,} pixel limit."
                        )
                        needs_ocr = False
                        needs_screenshot = False
                    if (needs_ocr or needs_screenshot) and render_session is not None:
                        on_phase("rendering_screenshot", page_number, analysis.page_count)
                        rendered = render_session.render_page(page_index, config.screenshots.dpi)
                except Exception as exc:
                    page_warnings.append(f"Page rendering failed: {exc}")

                try:
                    if needs_ocr and not ocr_available:
                        page_warnings.append(ocr_reason or "OCR is unavailable.")
                    elif needs_ocr and rendered is None:
                        page_warnings.append(
                            "OCR could not run because page rendering failed."
                        )
                    elif needs_ocr and rendered is not None:
                            on_phase("running_ocr", page_number, analysis.page_count)
                            ocr_text = self._ocr.extract_text(rendered, config.ocr.languages)
                            if ocr_text:
                                text = _combine_text(text, ocr_text)
                                ocr_used = True
                                ocr_used_any = True
                            else:
                                page_warnings.append("OCR returned no text.")
                except Exception as exc:
                    page_warnings.append(f"OCR failed: {exc}")

                try:
                    if needs_screenshot and rendered is not None:
                        screenshot_path = pages_dir / f"page_{page_number:03d}.png"
                        self._image_writer.write_png(
                            rendered, screenshot_path, overwrite=True
                        )
                        generated.append(screenshot_path)
                        screenshot_generated = True
                        assets.append(
                            _asset_record("page_screenshot", screenshot_path, page_number)
                        )
                except Exception as exc:
                    page_warnings.append(f"Screenshot writing failed: {exc}")
                finally:
                    if rendered is not None:
                        close = getattr(rendered.payload, "close", None)
                        if callable(close):
                            close()

                method = _extraction_method(had_direct_text, ocr_used)
                updated = replace(
                    page_analysis,
                    extraction_method=method,
                    ocr_used=ocr_used,
                    screenshot_generated=screenshot_generated,
                    extracted_images=tuple(assets),
                    extracted_tables=tuple(tables),
                    warnings=tuple(page_warnings),
                    errors=tuple(page_errors),
                )
                updated_pages.append(updated)
                page_texts.append(text)
                self._safe_log(
                    package_log,
                    f"page={page_number} classification={updated.classification.value} "
                    f"method={method} images={len(assets)} tables={len(tables)}",
                )

            enriched = replace(
                analysis,
                pages=tuple(updated_pages),
                warnings=tuple(warnings),
                errors=tuple(
                    f"Page {page.page_number}: {error}"
                    for page in updated_pages
                    for error in page.errors
                ),
            )
            document_id = str(
                uuid5(NAMESPACE_URL, f"pdf-intelligence:{analysis.source_pdf_sha256}")
            )
            stem = plan.sanitized_stem
            if config.output.markdown:
                on_phase("writing_markdown", analysis.page_count, analysis.page_count)
                markdown_path = root / f"{stem}.md"
                self._atomic.write_text(
                    markdown_path,
                    _markdown_document(
                        enriched,
                        tuple(page_texts),
                        document_id,
                        package_root=root,
                        preserve_page_references=(
                            config.extraction.preserve_page_references
                        ),
                    ),
                )
                generated.append(markdown_path)
            chunks = build_chunks(
                document_id=document_id,
                source_pdf=str(plan.source.path),
                source_pdf_sha256=analysis.source_pdf_sha256,
                page_texts=tuple(page_texts),
                pages=enriched.pages,
                settings=replace(
                    config.chunking,
                    enabled=config.output.jsonl_chunks or config.chunking.enabled,
                ),
                path_root=root,
            )
            if chunks:
                chunks_path = root / f"{stem}.chunks.jsonl"
                self._atomic.write_jsonl(
                    chunks_path, (_json_ready(asdict(chunk)) for chunk in chunks)
                )
                generated.append(chunks_path)
            if config.output.retain_original_pdf:
                original_path = root / "original" / f"{plan.sanitized_stem}.pdf"
                self._atomic.copy_verified(plan.source.path, original_path)
                generated.append(original_path)

            if sha256_file(plan.source.path) != analysis.source_pdf_sha256:
                raise RuntimeError(
                    "Source PDF changed during extraction; generated outputs are not "
                    "reported as a complete package."
                )

            if config.output.metadata_json:
                on_phase("writing_json", analysis.page_count, analysis.page_count)
                metadata_path = root / f"{stem}.metadata.json"
                self._atomic.write_json(
                    metadata_path,
                    _metadata_payload(
                        enriched,
                        document_id,
                        config,
                        generated,
                        ocr_available,
                        ocr_used_any,
                        extraction_started,
                        datetime.now(timezone.utc),
                        root,
                    ),
                )
                generated.append(metadata_path)

            report_path = root / "extraction_report.json"
            generated_with_report = tuple(generated) + (report_path,)
            self._atomic.write_json(
                report_path,
                _document_report(
                    enriched,
                    generated_with_report,
                    ocr_available,
                    ocr_used_any,
                    extraction_started,
                    datetime.now(timezone.utc),
                ),
            )
            generated.append(report_path)
            missing = [
                path
                for path in generated
                if not path.is_file() or path.stat().st_size <= 0
            ]
            if missing:
                raise OSError(
                    "Expected package outputs are missing or empty: "
                    + ", ".join(path.name for path in missing)
                )
            return enriched, tuple(generated), ocr_used_any, tuple(warnings)
        finally:
            if render_session is not None:
                render_session.close()
            document.close()

    def _extract_images(
        self,
        document: object,
        page: object,
        page_number: int,
        images_dir: Path,
        seen_hashes: set[str],
    ) -> tuple[list[ExtractedAsset], list[str]]:
        assets: list[ExtractedAsset] = []
        warnings: list[str] = []
        seen_xrefs: set[int] = set()
        for raw in page.get_images(full=True):  # type: ignore[union-attr]
            xref = int(raw[0])
            width, height = int(raw[2]), int(raw[3])
            if not xref or xref in seen_xrefs or width < 80 or height < 80:
                continue
            seen_xrefs.add(xref)
            try:
                image = document.extract_image(xref)  # type: ignore[union-attr]
                payload = bytes(image["image"])
                digest = hashlib.sha256(payload).hexdigest()
                if digest in seen_hashes:
                    continue
                seen_hashes.add(digest)
                extension = str(image.get("ext") or "png").lower()
                if extension not in {"png", "jpg", "jpeg", "webp", "tiff", "bmp"}:
                    extension = "bin"
                path = images_dir / (
                    f"page_{page_number:03d}_img_{len(assets) + 1:03d}.{extension}"
                )
                self._atomic.write_bytes(path, payload)
                assets.append(
                    ExtractedAsset(
                        kind="image",
                        path=path,
                        page_number=page_number,
                        sha256=digest,
                        byte_size=len(payload),
                    )
                )
            except Exception as exc:
                warnings.append(f"Image xref {xref} could not be extracted: {exc}")
        return assets, warnings

    def _extract_tables(
        self, page: object, page_number: int, tables_dir: Path
    ) -> tuple[list[ExtractedTable], list[str]]:
        tables: list[ExtractedTable] = []
        warnings: list[str] = []
        try:
            finder = getattr(page, "find_tables", None)
            if not callable(finder):
                return [], ["Table extraction is unavailable in this PyMuPDF version."]
            found = finder()
            for table in found.tables:
                rows = table.extract()
                normalized = [
                    ["" if cell is None else str(cell).strip() for cell in row]
                    for row in rows
                    if row
                ]
                meaningful = [
                    row for row in normalized if sum(bool(cell) for cell in row) >= 2
                ]
                columns = max((len(row) for row in meaningful), default=0)
                if len(meaningful) < 2 or columns < 2:
                    continue
                buffer = io.StringIO(newline="")
                csv.writer(buffer).writerows(meaningful)
                path = tables_dir / (
                    f"page_{page_number:03d}_table_{len(tables) + 1:03d}.csv"
                )
                self._atomic.write_text(path, buffer.getvalue())
                tables.append(
                    ExtractedTable(
                        path=path,
                        page_number=page_number,
                        row_count=len(meaningful),
                        column_count=columns,
                    )
                )
        except Exception as exc:
            warnings.append(f"Table detection failed: {exc}")
        return tables, warnings

    def _safe_log(self, path: Path, message: str) -> None:
        try:
            self._log_writer.write_line(path, message)
        except OSError:
            self._logger.exception("Could not write package log %s", path)


class ExtractionCancelled(RuntimeError):
    pass


def should_render_screenshot(
    classification: PdfClassification, mode: VisualArchiveMode
) -> bool:
    if mode == VisualArchiveMode.DISABLED:
        return False
    if mode == VisualArchiveMode.ALL_PAGES:
        return True
    if mode == VisualArchiveMode.SCANNED_ONLY:
        return classification == PdfClassification.SCANNED
    return classification in {
        PdfClassification.SCANNED,
        PdfClassification.MIXED,
        PdfClassification.IMAGE_HEAVY,
    }


def _combine_text(direct: str, ocr: str) -> str:
    if not direct:
        return ocr
    if ocr in direct:
        return direct
    return f"{direct}\n\n### OCR fallback\n\n{ocr}"


def _extraction_method(had_direct_text: bool, ocr_used: bool) -> str:
    if ocr_used and had_direct_text:
        return "direct_text+ocr"
    if ocr_used:
        return "ocr"
    return "direct_text" if had_direct_text else "none"


def _asset_record(kind: str, path: Path, page_number: int) -> ExtractedAsset:
    payload = path.read_bytes()
    return ExtractedAsset(
        kind=kind,
        path=path,
        page_number=page_number,
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _markdown_document(
    analysis: PdfDocumentAnalysis,
    page_texts: tuple[str, ...],
    document_id: str,
    package_root: Path | None = None,
    preserve_page_references: bool = True,
) -> str:
    root = analysis.source_pdf
    lines = [
        f"# {analysis.title or analysis.source_pdf.stem}",
        "",
        f"- Source: `{analysis.source_pdf.name}`",
        f"- Document ID: `{document_id}`",
        f"- SHA-256: `{analysis.source_pdf_sha256}`",
        f"- Document type: `{analysis.classification.value}`",
        f"- Pages: {analysis.page_count}",
        "",
        "---",
    ]
    package_root = package_root or next(
        (
            asset.path.parents[2]
            for page in analysis.pages
            for asset in page.extracted_images
        ),
        None,
    )
    for page, text in zip(analysis.pages, page_texts, strict=True):
        lines.extend(["", f"## Page {page.page_number}", ""])
        if preserve_page_references:
            lines.extend(
                [
                    (
                        f"Provenance: page {page.page_number}; "
                        f"classification: `{page.classification.value}`; "
                        f"extraction: `{page.extraction_method}`."
                    ),
                    "",
                ]
            )
        lines.append(text or "_No extractable text._")
        for asset in page.extracted_images:
            if package_root is not None:
                rel = _relative(asset.path, package_root)
                label = "Screenshot" if asset.kind == "page_screenshot" else "Figure"
                lines.extend(["", f"![{label} from page {page.page_number}]({rel})"])
        for table in page.extracted_tables:
            if package_root is not None:
                rel = _relative(table.path, package_root)
                lines.extend(["", f"Table: [{Path(rel).name}]({rel})"])
        for warning in page.warnings:
            lines.extend(["", f"> Warning: {warning}"])
        for error in page.errors:
            lines.extend(["", f"> Error: {error}"])
        lines.extend(["", "---"])
    return "\n".join(lines).rstrip() + "\n"


def _page_payload(page: PdfPageAnalysis, root: Path | None = None) -> dict[str, object]:
    return {
        "page_number": page.page_number,
        "width": page.width,
        "height": page.height,
        "rotation": page.rotation,
        "direct_text_char_count": page.direct_text_char_count,
        "direct_word_count": page.direct_word_count,
        "text_block_count": page.text_block_count,
        "image_count": page.image_count,
        "estimated_image_coverage_ratio": page.estimated_image_coverage_ratio,
        "has_large_full_page_image": page.has_large_full_page_image,
        "has_extractable_text": page.has_extractable_text,
        "classification": page.classification.value,
        "extraction_method": page.extraction_method,
        "ocr_used": page.ocr_used,
        "screenshot_generated": page.screenshot_generated,
        "extracted_images": [
            {
                "kind": asset.kind,
                "path": _relative(asset.path, root) if root else str(asset.path),
                "sha256": asset.sha256,
                "byte_size": asset.byte_size,
            }
            for asset in page.extracted_images
        ],
        "extracted_tables": [
            {
                "path": _relative(table.path, root) if root else str(table.path),
                "row_count": table.row_count,
                "column_count": table.column_count,
            }
            for table in page.extracted_tables
        ],
        "warnings": list(page.warnings),
        "errors": list(page.errors),
    }


def _metadata_payload(
    analysis: PdfDocumentAnalysis,
    document_id: str,
    config: PdfIntelligenceConfig,
    generated: list[Path],
    ocr_available: bool,
    ocr_used: bool,
    extraction_started: datetime,
    extraction_completed: datetime,
    package_root: Path,
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "status": (
            "completed_with_warnings"
            if analysis.warnings or analysis.errors
            else "completed"
        ),
        "document_id": document_id,
        "source_pdf": str(analysis.source_pdf),
        "original_filename": analysis.source_pdf.name,
        "source_pdf_sha256": analysis.source_pdf_sha256,
        "page_count": analysis.page_count,
        "document_classification": analysis.classification.value,
        "extraction_started_at": extraction_started.isoformat(),
        "extraction_completed_at": extraction_completed.isoformat(),
        "tool_version": _tool_version(),
        "output_modes": {
            "markdown": config.output.markdown,
            "metadata_json": config.output.metadata_json,
            "jsonl_chunks": config.output.jsonl_chunks or config.chunking.enabled,
            "visual_archive": config.screenshots.mode.value,
            "retain_original_pdf": config.output.retain_original_pdf,
        },
        "selected_dpi": config.screenshots.dpi,
        "ocr_enabled": config.ocr.enabled,
        "ocr_available": ocr_available,
        "ocr_used": ocr_used,
        "ocr_engine": config.ocr.engine,
        "total_pages_text_based": analysis.count(PdfClassification.TEXT_BASED),
        "total_pages_scanned": analysis.count(PdfClassification.SCANNED),
        "total_pages_mixed": analysis.count(PdfClassification.MIXED),
        "total_pages_image_heavy": analysis.count(PdfClassification.IMAGE_HEAVY),
        "total_pages_blank": analysis.count(PdfClassification.BLANK),
        "total_pages_failed": analysis.count(PdfClassification.FAILED),
        "assets": [
            _relative(path, package_root)
            for path in generated
            if "assets" in path.parts
        ],
        "tables": [
            _relative(path, package_root)
            for path in generated
            if "tables" in path.parts
        ],
        "per_page_records": [
            _page_payload(page, package_root) for page in analysis.pages
        ],
        "warnings": list(analysis.warnings),
        "errors": list(analysis.errors),
    }


def _document_report(
    analysis: PdfDocumentAnalysis,
    generated: tuple[Path, ...],
    ocr_available: bool,
    ocr_used: bool,
    started_at: datetime,
    completed_at: datetime,
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "status": (
            "completed_with_warnings"
            if analysis.warnings or analysis.errors
            else "completed"
        ),
        "source_pdf": str(analysis.source_pdf),
        "source_pdf_sha256": analysis.source_pdf_sha256,
        "page_count": analysis.page_count,
        "page_ledger_complete": analysis.page_ledger_complete,
        "document_classification": analysis.classification.value,
        "started_at": started_at.isoformat(),
        "completed_at": completed_at.isoformat(),
        "elapsed_seconds": (completed_at - started_at).total_seconds(),
        "cancelled": False,
        "ocr_available": ocr_available,
        "ocr_used": ocr_used,
        "generated_files": [str(path) for path in generated],
        "pages": [_page_payload(page) for page in analysis.pages],
        "warnings": list(analysis.warnings),
        "errors": list(analysis.errors),
    }


def _json_ready(value: object) -> object:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return [_json_ready(item) for item in value]
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    return value


def _tool_version() -> str:
    try:
        return version("robocopy-orchestrator")
    except PackageNotFoundError:
        return "development"
