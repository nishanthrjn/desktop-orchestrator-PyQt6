"""Cancellable batch orchestration for local notebook extraction."""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from app.application.services.jupyter_chunker import build_notebook_chunks
from app.application.services.jupyter_output_planner import JupyterOutputPlanner
from app.application.services.pdf_export_file_naming import canonical_path_key, sanitize_pdf_stem
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.jupyter_extractor_models import (
    BatchNotebookExtractionResult, NotebookDocumentResult, NotebookExtractionRequest,
    NotebookPhase, NotebookProgress, NotebookStatus,
)
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter, sha256_file
from app.infrastructure.jupyter_extractor.combined_exporter import build_combined_markdown
from app.infrastructure.jupyter_extractor.markdown_exporter import NotebookExportCancelled
from app.infrastructure.jupyter_extractor.notebook_parser import NotebookParseError


class JupyterExtractionService:
    def __init__(self, *, parser: object, analyzer: object, markdown_exporter: object,
                 output_planner: JupyterOutputPlanner, report_exporter: object,
                 writer: AtomicFileWriter, log_writer: object,
                 logger: logging.Logger) -> None:
        self._parser = parser
        self._analyzer = analyzer
        self._markdown_exporter = markdown_exporter
        self._planner = output_planner
        self._reporter = report_exporter
        self._writer = writer
        self._log_writer = log_writer
        self._logger = logger
        self._cache: OrderedDict[
            tuple[str, int, int, str, int, int], object
        ] = OrderedDict()

    def run(self, request: NotebookExtractionRequest, *, job_id: str, log_file: Path,
            on_event: object, is_cancelled: object) -> BatchNotebookExtractionResult:
        started = datetime.now(timezone.utc).isoformat()
        self._log(log_file, f"Notebook extraction started: operation={request.operation.value}")
        plan = None
        if request.operation.value == "extract":
            plan = self._planner.plan(
                request.sources, request.destination, request.config.output.output_folder_name,
                request.config.safety.overwrite_policy,
            )
            plan.output_root.mkdir(parents=True, exist_ok=True)
            self._planner.mark_owned(plan, request.sources)
        documents: list[NotebookDocumentResult] = []
        combined_items: list[tuple[str, str]] = []
        all_chunks: list[object] = []
        total = len(request.sources)
        for notebook_index, source in enumerate(request.sources, start=1):
            if is_cancelled():  # type: ignore[operator]
                documents.extend(
                    NotebookDocumentResult(item.path, NotebookStatus.CANCELLED,
                                           warnings=("Not started because cancellation was requested.",))
                    for item in request.sources[notebook_index - 1:]
                )
                break
            try:
                self._emit(on_event, NotebookPhase.VALIDATING,
                           f"Validating {source.path.name}", notebook_index, total,
                           notebook_name=source.path.name)
                stat = source.path.stat()
                if stat.st_size != source.file_size or stat.st_mtime_ns != source.modified_ns:
                    raise OSError("Notebook changed after it was selected.")
                digest = sha256_file(source.path)
                cache_key = (
                    canonical_path_key(source.path), stat.st_size, stat.st_mtime_ns,
                    digest, request.config.safety.large_notebook_mb,
                    request.config.safety.max_output_text_chars,
                )
                analysis = self._cache.get(cache_key)
                if analysis is None:
                    notebook = self._parser.parse(source.path)
                    self._emit(on_event, NotebookPhase.ANALYZING,
                               f"Analyzing {source.path.name}", notebook_index, total,
                               notebook_name=source.path.name)
                    analysis = self._analyzer.analyze(
                        source, notebook, request.config, is_cancelled=is_cancelled,
                        on_cell=lambda current, count: self._emit(
                            on_event, NotebookPhase.ANALYZING,
                            f"Analyzing {source.path.name}: cell {current}/{count}",
                            notebook_index, total, current, count,
                            source.path.name,
                        ),
                    )
                    self._cache[cache_key] = analysis
                    while len(self._cache) > 64:
                        self._cache.popitem(last=False)
                else:
                    self._cache.move_to_end(cache_key)
                if request.operation.value == "analyze":
                    status = (
                        NotebookStatus.COMPLETED_WITH_WARNINGS
                        if analysis.warnings or analysis.unsupported_output_types
                        else NotebookStatus.COMPLETED
                    )
                    documents.append(NotebookDocumentResult(
                        source.path, status, analysis=analysis,
                        warnings=analysis.warnings,
                    ))
                    continue
                safe_stem = sanitize_pdf_stem(source.path.name)
                prefix = f"{notebook_index:02d}_{safe_stem}"
                markdown_path = plan.markdown_dir / f"{prefix}.md"
                if (request.config.safety.overwrite_policy == PdfExportOverwritePolicy.SKIP
                        and markdown_path.exists()):
                    documents.append(NotebookDocumentResult(
                        source.path, NotebookStatus.COMPLETED_WITH_WARNINGS,
                        analysis=analysis, markdown_path=markdown_path,
                        warnings=("Existing notebook Markdown was skipped.",),
                    ))
                    continue
                self._emit(on_event, NotebookPhase.EXTRACTING_MARKDOWN,
                           f"Extracting {source.path.name}", notebook_index, total,
                           notebook_name=source.path.name)
                markdown, cells, assets, chunk_cells = self._markdown_exporter.export(
                    analysis, markdown_path, plan.assets_dir / prefix, request.config,
                    is_cancelled=is_cancelled,
                    on_cell=lambda current, count: self._emit(
                        on_event, NotebookPhase.EXTRACTING_MARKDOWN,
                        f"Extracting {source.path.name}: cell {current}/{count}",
                        notebook_index, total, current, count,
                        source.path.name,
                    ),
                )
                chunks = build_notebook_chunks(
                    analysis, chunk_cells, request.config.chunking, created_at=started
                )
                all_chunks.extend(chunks)
                combined_items.append((prefix, markdown))
                warnings = tuple(
                    warning for cell in cells for warning in cell.warnings
                ) + analysis.warnings
                documents.append(NotebookDocumentResult(
                    source.path,
                    NotebookStatus.COMPLETED_WITH_WARNINGS if warnings else NotebookStatus.COMPLETED,
                    analysis=analysis,
                    markdown_path=markdown_path if request.config.output.separate_markdown else None,
                    assets=assets, cells=cells, chunks=chunks, warnings=warnings,
                ))
            except (InterruptedError, NotebookExportCancelled):
                documents.append(NotebookDocumentResult(
                    source.path, NotebookStatus.CANCELLED,
                    warnings=("Cancelled before this notebook completed.",),
                ))
                documents.extend(
                    NotebookDocumentResult(item.path, NotebookStatus.CANCELLED,
                                           warnings=("Not started because cancellation was requested.",))
                    for item in request.sources[notebook_index:]
                )
                break
            except (NotebookParseError, OSError, ValueError) as exc:
                self._logger.warning("Notebook failed: %s: %s", source.path, exc)
                self._log(log_file, f"FAILED {source.path}: {exc}")
                documents.append(NotebookDocumentResult(
                    source.path, NotebookStatus.FAILED, errors=(str(exc),)
                ))
            except Exception as exc:
                self._logger.exception("Unexpected notebook extraction failure: %s", source.path)
                self._log(log_file, f"FAILED {source.path}: unexpected error: {exc}")
                documents.append(NotebookDocumentResult(
                    source.path, NotebookStatus.FAILED,
                    errors=(f"Unexpected error: {exc}",),
                ))

        cancelled = any(item.status == NotebookStatus.CANCELLED for item in documents)
        failures = any(item.status == NotebookStatus.FAILED for item in documents)
        warnings = any(item.status == NotebookStatus.COMPLETED_WITH_WARNINGS for item in documents)
        status = (
            NotebookStatus.CANCELLED if cancelled else
            NotebookStatus.COMPLETED_WITH_WARNINGS if failures or warnings else
            NotebookStatus.COMPLETED
        )
        combined_path = metadata_path = chunks_path = report_path = None
        completed_at = datetime.now(timezone.utc).isoformat()
        if plan is not None:
            if request.config.output.combined_markdown and combined_items:
                self._emit(on_event, NotebookPhase.WRITING_COMBINED_MARKDOWN,
                           "Writing combined Markdown", total, total)
                combined_path = self._writer.write_text(
                    plan.output_root / "ALL_NOTEBOOKS_COMBINED.md",
                    build_combined_markdown(tuple(combined_items), request.config.markdown),
                )
            if request.config.output.jsonl_chunks:
                self._emit(on_event, NotebookPhase.WRITING_JSONL,
                           "Writing JSONL chunks", total, total)
                chunks_path = self._writer.write_jsonl(
                    plan.output_root / "chunks.jsonl",
                    (_record(item) for item in all_chunks),
                )
            readme = _readme(request, documents)
            self._writer.write_text(plan.output_root / "00_README.md", readme)
            provisional = BatchNotebookExtractionResult(
                job_id, status, request.operation, started, completed_at,
                plan.output_root, log_file, tuple(documents),
                combined_path, None, chunks_path, None, cancelled,
            )
            if request.config.output.metadata_json:
                self._emit(on_event, NotebookPhase.WRITING_METADATA,
                           "Writing metadata", total, total)
                metadata_path = self._writer.write_json(
                    plan.output_root / "metadata.json",
                    _metadata(provisional, request.config),
                )
            provisional = replace(provisional, metadata_path=metadata_path)
            report_path = self._reporter.export(
                provisional, plan.reports_dir / "extraction_report.json"
            )
        result = BatchNotebookExtractionResult(
            job_id, status, request.operation, started, completed_at,
            plan.output_root if plan else None, log_file, tuple(documents),
            combined_path, metadata_path, chunks_path, report_path, cancelled,
        )
        self._emit(on_event, NotebookPhase.COMPLETE,
                   f"Notebook extraction finished: {status.value}", total, total)
        self._log(log_file, f"Notebook extraction finished: status={status.value}")
        return result

    @staticmethod
    def _emit(callback: object, phase: NotebookPhase, activity: str,
              current_notebook: int, total_notebooks: int,
              current_cell: int = 0, total_cells: int = 0,
              notebook_name: str | None = None) -> None:
        notebook_fraction = current_cell / max(1, total_cells)
        overall = (
            100 if phase == NotebookPhase.COMPLETE else
            int(100 * ((current_notebook - 1 + notebook_fraction)
                       / max(1, total_notebooks)))
        )
        callback(NotebookProgress(  # type: ignore[operator]
            phase, activity, min(100, overall),
            int(100 * notebook_fraction), current_notebook=notebook_name,
            current_cell=current_cell,
            total_cells=total_cells, completed_notebooks=current_notebook - 1,
            total_notebooks=total_notebooks,
        ))

    def _log(self, path: Path, message: str) -> None:
        try:
            self._log_writer.write_line(path, message)
        except OSError:
            self._logger.exception("Could not write notebook job log: %s", path)


def _record(value: object) -> dict:
    result = asdict(value)
    return result


def _metadata(result: BatchNotebookExtractionResult, config: object) -> dict:
    notebooks = []
    for item in result.notebooks:
        if not item.analysis:
            notebooks.append({"source_path": str(item.source), "status": item.status.value,
                              "errors": list(item.errors)})
            continue
        analysis = item.analysis
        record = {
            "notebook_id": analysis.notebook_id,
            "source_path": str(item.source),
            "original_filename": item.source.name,
            "sha256": analysis.source_sha256,
            "cell_count": analysis.cell_count,
            "markdown_cell_count": analysis.markdown_cell_count,
            "code_cell_count": analysis.code_cell_count,
            "raw_cell_count": analysis.raw_cell_count,
            "output_cell_count": analysis.output_cell_count,
            "image_output_count": analysis.image_output_count,
            "extracted_markdown_path": str(item.markdown_path) if item.markdown_path else None,
            "assets": [asset.path.as_posix() for asset in item.assets],
            "cells": [_record(cell) for cell in item.cells],
            "warnings": list(item.warnings), "errors": list(item.errors),
        }
        if config.content.include_raw_metadata and isinstance(analysis.raw_notebook, dict):
            record["raw_metadata"] = analysis.raw_notebook.get("metadata", {})
        notebooks.append(record)
    return {
        "extraction_started_at": result.started_at,
        "extraction_completed_at": result.completed_at,
        "output_folder": str(result.output_folder) if result.output_folder else None,
        "total_notebooks": len(result.notebooks),
        "total_cells": result.total_cells,
        "total_markdown_cells": sum(
            item.analysis.markdown_cell_count for item in result.notebooks if item.analysis
        ),
        "total_code_cells": sum(
            item.analysis.code_cell_count for item in result.notebooks if item.analysis
        ),
        "total_output_cells": sum(
            item.analysis.output_cell_count for item in result.notebooks if item.analysis
        ),
        "total_images_extracted": sum(len(item.assets) for item in result.notebooks),
        "per_notebook": notebooks,
        "warnings": [warning for item in result.notebooks for warning in item.warnings],
        "errors": [error for item in result.notebooks for error in item.errors],
    }


def _readme(request: NotebookExtractionRequest,
            documents: list[NotebookDocumentResult]) -> str:
    succeeded = sum(item.status in {
        NotebookStatus.COMPLETED, NotebookStatus.COMPLETED_WITH_WARNINGS
    } for item in documents)
    return (
        "# Jupyter Notebook Extraction\n\n"
        "Generated locally without executing notebook code or uploading files.\n\n"
        f"- Selected notebooks: {len(request.sources)}\n"
        f"- Completed notebooks: {succeeded}\n"
        f"- Failed notebooks: {sum(item.status == NotebookStatus.FAILED for item in documents)}\n"
        f"- Cancelled notebooks: {sum(item.status == NotebookStatus.CANCELLED for item in documents)}\n"
    )
