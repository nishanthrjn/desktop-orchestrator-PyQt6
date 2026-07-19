"""Cancellable batch orchestration for analysis and extraction."""

from __future__ import annotations

import logging
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from app.application.services.pdf_intelligence_config import PdfIntelligenceConfig
from app.application.services.pdf_export_file_naming import canonical_path_key
from app.application.services.pdf_intelligence_output_planner import (
    PdfIntelligenceOutputPlanner,
    ensure_intelligence_source_marker,
)
from app.domain.enums import MessageLevel, PdfExportOverwritePolicy
from app.domain.pdf_intelligence_models import (
    PdfClassification,
    PdfDocumentAnalysis,
    PdfIntelligenceBatchResult,
    PdfIntelligenceDocumentResult,
    PdfIntelligenceOperation,
    PdfIntelligencePhase,
    PdfIntelligenceProgress,
    PdfIntelligenceRequest,
    PdfIntelligenceStatus,
)
from app.domain.ports import (
    PdfIntelligenceAnalyzer,
    PdfIntelligencePackageExporter,
    PdfIntelligenceReportExporterPort,
    PdfOcrExtractor,
)
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.filesystem.atomic_file_writer import sha256_file
from app.infrastructure.pdf_intelligence.package_writer import ExtractionCancelled
from app.infrastructure.pdf_intelligence.pymupdf_analyzer import (
    AnalysisCancelled,
    PdfCorruptedError,
    PdfEncryptedError,
)

ProgressCallback = Callable[[PdfIntelligenceProgress], None]
CancellationCheck = Callable[[], bool]


class PdfIntelligenceService:
    def __init__(
        self,
        *,
        analyzer: PdfIntelligenceAnalyzer,
        package_writer: PdfIntelligencePackageExporter,
        output_planner: PdfIntelligenceOutputPlanner,
        report_exporter: PdfIntelligenceReportExporterPort,
        ocr: PdfOcrExtractor,
        log_writer: OperationLogWriter,
        logger: logging.Logger,
    ) -> None:
        self._analyzer = analyzer
        self._package_writer = package_writer
        self._output_planner = output_planner
        self._report_exporter = report_exporter
        self._ocr = ocr
        self._log_writer = log_writer
        self._logger = logger
        self._analysis_cache: OrderedDict[
            tuple[str, int, int, str, object], PdfDocumentAnalysis
        ] = OrderedDict()

    def run(
        self,
        request: PdfIntelligenceRequest,
        *,
        job_id: str,
        log_file: Path,
        on_event: ProgressCallback,
        is_cancelled: CancellationCheck,
    ) -> PdfIntelligenceBatchResult:
        started = datetime.now().astimezone()
        documents: list[PdfIntelligenceDocumentResult] = []
        batch_warnings: list[str] = []
        batch_errors: list[str] = []
        total_pages = sum(source.page_count for source in request.sources)
        processed_pages = 0
        extracted_pages = 0
        work_multiplier = (
            2 if request.operation == PdfIntelligenceOperation.EXTRACT else 1
        )
        total_work_units = total_pages * work_multiplier
        plans = (
            self._output_planner.plan(
                request.sources,
                request.destination,  # type: ignore[arg-type]
                request.overwrite_policy,
            )
            if request.operation == PdfIntelligenceOperation.EXTRACT
            else ()
        )

        self._log(log_file, f"PDF Intelligence {request.operation.value} started.")
        for pdf_index, source in enumerate(request.sources, start=1):
            document_started = datetime.now().astimezone()
            authoritative_count_applied = False
            analyzed_pages: list[object] = []
            analysis: PdfDocumentAnalysis | None = None
            output_directory: Path | None = None
            if is_cancelled():
                documents.append(
                    PdfIntelligenceDocumentResult(
                        source_pdf=source.path,
                        status=PdfIntelligenceStatus.CANCELLED,
                        analysis=None,
                        output_directory=None,
                        started_at=document_started,
                        completed_at=datetime.now().astimezone(),
                        warnings=("Not started because cancellation was requested.",),
                    )
                )
                continue
            try:
                def page_analyzed(page: object, current_count: int) -> None:
                    nonlocal processed_pages, total_pages, total_work_units
                    nonlocal authoritative_count_applied
                    if (
                        not authoritative_count_applied
                        and current_count != source.page_count
                    ):
                        total_pages += current_count - source.page_count
                        total_work_units = total_pages * work_multiplier
                    authoritative_count_applied = True
                    processed_pages += 1
                    analyzed_pages.append(page)
                    on_event(
                        PdfIntelligenceProgress(
                            phase=PdfIntelligencePhase.ANALYZING,
                            level=MessageLevel.INFO,
                            activity=(
                                f"Analyzing {source.path.name}: "
                                f"page {page.page_number} of {current_count}"
                            ),
                            current_pdf=source.path,
                            current_pdf_index=pdf_index,
                            total_pdfs=len(request.sources),
                            current_page=page.page_number,
                            current_pdf_pages=current_count,
                            processed_pages=processed_pages,
                            total_pages=total_pages,
                            text_pages=sum(
                                candidate.classification
                                == PdfClassification.TEXT_BASED
                                for candidate in analyzed_pages
                            ),
                            failed_pages=int(
                                sum(
                                    candidate.classification
                                    == PdfClassification.FAILED
                                    for candidate in analyzed_pages
                                )
                            ),
                            completed_work_units=processed_pages + extracted_pages,
                            total_work_units=total_work_units,
                        )
                    )

                current_stat_for_cache = source.path.stat()
                current_sha256 = sha256_file(source.path)
                cache_key = (
                    canonical_path_key(source.path),
                    current_stat_for_cache.st_size,
                    current_stat_for_cache.st_mtime_ns,
                    current_sha256,
                    request.config.classification,
                )
                analysis = self._analysis_cache.get(cache_key)
                if analysis is None:
                    analysis = self._analyzer.analyze(
                        source.path,
                        request.config.classification,
                        is_cancelled=is_cancelled,
                        on_page=page_analyzed,
                    )
                    if analysis.source_pdf_sha256 == current_sha256:
                        self._analysis_cache[cache_key] = analysis
                        self._analysis_cache.move_to_end(cache_key)
                        while len(self._analysis_cache) > 64:
                            self._analysis_cache.popitem(last=False)
                else:
                    self._analysis_cache.move_to_end(cache_key)
                    self._log(
                        log_file,
                        f"Reusing unchanged page analysis for {source.path}.",
                    )
                    for cached_page in analysis.pages:
                        if is_cancelled():
                            raise AnalysisCancelled("PDF analysis was cancelled.")
                        page_analyzed(cached_page, analysis.page_count)
                reconciliation_warnings: list[str] = []
                try:
                    current_stat = source.path.stat()
                    if (
                        current_stat.st_size != source.file_size
                        or current_stat.st_mtime_ns != source.modified_ns
                    ):
                        reconciliation_warnings.append(
                            "Source PDF changed after selection; analysis-time content is authoritative."
                        )
                except OSError as exc:
                    raise RuntimeError(
                        f"Source PDF became unavailable after selection: {exc}"
                    ) from exc
                if analysis.page_count != source.page_count:
                    reconciliation_warnings.append(
                        f"Page count changed after validation: "
                        f"{source.page_count} -> {analysis.page_count}."
                    )
                if reconciliation_warnings:
                    analysis = replace(
                        analysis,
                        warnings=analysis.warnings
                        + tuple(reconciliation_warnings),
                    )
                warnings = list(analysis.warnings)
                generated: tuple[Path, ...] = ()
                ocr_available, ocr_reason = self._ocr.availability()
                ocr_used = False
                if request.config.ocr.enabled and not ocr_available and ocr_reason:
                    warnings.append(ocr_reason)
                    analysis = replace(
                        analysis,
                        warnings=analysis.warnings + (ocr_reason,),
                    )
                if request.operation == PdfIntelligenceOperation.EXTRACT:
                    plan = plans[pdf_index - 1]
                    output_directory = plan.output_directory
                    if (
                        request.overwrite_policy == PdfExportOverwritePolicy.SKIP
                        and output_directory.exists()
                        and any(output_directory.iterdir())
                    ):
                        warnings.append("Existing source-owned package was skipped.")
                    else:
                        output_directory.mkdir(
                            parents=True,
                            exist_ok=request.overwrite_policy
                            != PdfExportOverwritePolicy.UNIQUE_FOLDER,
                        )
                        ensure_intelligence_source_marker(
                            output_directory, source.path
                        )

                        def phase(
                            phase_name: str, page_number: int, page_count: int
                        ) -> None:
                            nonlocal extracted_pages
                            phase_enum = PdfIntelligencePhase(phase_name)
                            if phase_enum == PdfIntelligencePhase.EXTRACTING_TEXT:
                                extracted_pages += 1
                            on_event(
                                PdfIntelligenceProgress(
                                    phase=phase_enum,
                                    level=MessageLevel.INFO,
                                    activity=(
                                        f"{phase_name.replace('_', ' ').title()} "
                                        f"{source.path.name}: page {page_number} of {page_count}"
                                    ),
                                    current_pdf=source.path,
                                    current_pdf_index=pdf_index,
                                    total_pdfs=len(request.sources),
                                    current_page=page_number,
                                    current_pdf_pages=page_count,
                                    processed_pages=processed_pages,
                                    total_pages=total_pages,
                                    completed_work_units=(
                                        processed_pages + extracted_pages
                                    ),
                                    total_work_units=total_work_units,
                                )
                            )

                        analysis, generated, ocr_used, package_warnings = (
                            self._package_writer.extract(
                                plan,
                                analysis,
                                request.config,
                                is_cancelled=is_cancelled,
                                on_phase=phase,
                            )
                        )
                        warnings.extend(package_warnings)
                status = (
                    PdfIntelligenceStatus.COMPLETED_WITH_WARNINGS
                    if warnings or analysis.errors
                    else PdfIntelligenceStatus.COMPLETED
                )
                documents.append(
                    PdfIntelligenceDocumentResult(
                        source_pdf=source.path,
                        status=status,
                        analysis=analysis,
                        output_directory=output_directory,
                        generated_files=generated,
                        ocr_available=ocr_available,
                        ocr_used=ocr_used,
                        started_at=document_started,
                        completed_at=datetime.now().astimezone(),
                        warnings=tuple(dict.fromkeys(warnings)),
                        errors=analysis.errors,
                    )
                )
            except AnalysisCancelled:
                documents.append(
                    PdfIntelligenceDocumentResult(
                        source_pdf=source.path,
                        status=PdfIntelligenceStatus.CANCELLED,
                        analysis=None,
                        output_directory=(
                            plans[pdf_index - 1].output_directory if plans else None
                        ),
                        started_at=document_started,
                        completed_at=datetime.now().astimezone(),
                        warnings=("Cancellation was requested.",),
                    )
                )
            except ExtractionCancelled:
                partial_files = (
                    tuple(
                        path
                        for path in output_directory.rglob("*")
                        if path.is_file()
                    )
                    if output_directory and output_directory.exists()
                    else ()
                )
                documents.append(
                    PdfIntelligenceDocumentResult(
                        source_pdf=source.path,
                        status=PdfIntelligenceStatus.CANCELLED,
                        analysis=analysis,
                        output_directory=output_directory,
                        generated_files=partial_files,
                        ocr_available=self._ocr.availability()[0],
                        started_at=document_started,
                        completed_at=datetime.now().astimezone(),
                        warnings=(
                            "Cancellation was requested; completed outputs were preserved.",
                        ),
                    )
                )
            except PdfEncryptedError as exc:
                documents.append(
                    self._open_failure(
                        source.path,
                        PdfClassification.ENCRYPTED,
                        str(exc),
                        document_started,
                    )
                )
            except PdfCorruptedError as exc:
                documents.append(
                    self._open_failure(
                        source.path,
                        PdfClassification.CORRUPTED,
                        str(exc),
                        document_started,
                    )
                )
            except Exception as exc:
                self._logger.exception("PDF Intelligence failed for %s", source.path)
                message = str(exc) or exc.__class__.__name__
                batch_errors.append(f"{source.path.name}: {message}")
                documents.append(
                    PdfIntelligenceDocumentResult(
                        source_pdf=source.path,
                        status=PdfIntelligenceStatus.FAILED,
                        analysis=None,
                        output_directory=(
                            plans[pdf_index - 1].output_directory if plans else None
                        ),
                        started_at=document_started,
                        completed_at=datetime.now().astimezone(),
                        errors=(message,),
                    )
                )

        cancelled = any(
            document.status == PdfIntelligenceStatus.CANCELLED
            for document in documents
        )
        if cancelled:
            status = PdfIntelligenceStatus.CANCELLED
        elif documents and all(
            document.status == PdfIntelligenceStatus.FAILED for document in documents
        ):
            status = PdfIntelligenceStatus.FAILED
        elif any(
            document.status
            in {
                PdfIntelligenceStatus.FAILED,
                PdfIntelligenceStatus.COMPLETED_WITH_WARNINGS,
            }
            for document in documents
        ):
            status = PdfIntelligenceStatus.COMPLETED_WITH_WARNINGS
        else:
            status = PdfIntelligenceStatus.COMPLETED
        result = PdfIntelligenceBatchResult(
            job_id=job_id,
            operation=request.operation,
            status=status,
            documents=tuple(documents),
            started_at=started,
            completed_at=datetime.now().astimezone(),
            log_file=log_file,
            cancelled=cancelled,
            warnings=tuple(batch_warnings),
            errors=tuple(batch_errors),
        )
        if request.operation == PdfIntelligenceOperation.EXTRACT and request.destination:
            self._report_exporter.export(
                result, _unique_batch_report_path(request.destination)
            )
        on_event(
            PdfIntelligenceProgress(
                phase=(
                    PdfIntelligencePhase.FAILED
                    if status == PdfIntelligenceStatus.FAILED
                    else PdfIntelligencePhase.COMPLETE
                ),
                level=(
                    MessageLevel.ERROR
                    if status == PdfIntelligenceStatus.FAILED
                    else (
                        MessageLevel.WARNING
                        if status
                        in {
                            PdfIntelligenceStatus.CANCELLED,
                            PdfIntelligenceStatus.COMPLETED_WITH_WARNINGS,
                        }
                        else MessageLevel.SUCCESS
                    )
                ),
                activity=f"PDF Intelligence finished: {status.value}",
                total_pdfs=len(request.sources),
                processed_pages=processed_pages,
                total_pages=total_pages,
                completed_work_units=(
                    total_work_units
                    if status
                    in {
                        PdfIntelligenceStatus.COMPLETED,
                        PdfIntelligenceStatus.COMPLETED_WITH_WARNINGS,
                    }
                    else processed_pages + extracted_pages
                ),
                total_work_units=total_work_units,
            )
        )
        self._log(log_file, f"PDF Intelligence finished: status={status.value}")
        return result

    @staticmethod
    def _open_failure(
        source: Path,
        classification: PdfClassification,
        message: str,
        started: datetime,
    ) -> PdfIntelligenceDocumentResult:
        analysis = PdfDocumentAnalysis(
            source_pdf=source,
            source_pdf_sha256="",
            page_count=0,
            classification=classification,
            pages=(),
            errors=(message,),
        )
        return PdfIntelligenceDocumentResult(
            source_pdf=source,
            status=PdfIntelligenceStatus.FAILED,
            analysis=analysis,
            output_directory=None,
            started_at=started,
            completed_at=datetime.now().astimezone(),
            errors=(message,),
        )

    def _log(self, path: Path, message: str) -> None:
        try:
            self._log_writer.write_line(path, message)
        except OSError:
            self._logger.exception("Could not write PDF Intelligence log %s", path)


def _unique_batch_report_path(destination: Path) -> Path:
    candidate = destination / "batch_report.json"
    suffix = 2
    while candidate.exists():
        candidate = destination / f"batch_report_{suffix}.json"
        suffix += 1
    return candidate
