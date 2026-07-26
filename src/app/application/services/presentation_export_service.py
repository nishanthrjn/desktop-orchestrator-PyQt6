"""Cancellable PPTX-to-PDF-to-PNG batch orchestration."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from time import monotonic

from app.application.services.presentation_output_planner import PresentationOutputPlanner
from app.domain.enums import PdfExportOverwritePolicy, StitchingStatus
from app.domain.pdf_export_models import (
    ImageOutputFormat, PdfConversionRequest, PdfDocumentInfo,
    PngCompressionOptions, StitchingOptions,
)
from app.domain.presentation_export_models import (
    PresentationBatchResult, PresentationProgress, PresentationRequest,
    PresentationResult, PresentationStage, PresentationStatus,
)


class PresentationExportService:
    def __init__(self, *, converter: object, pdf_renderer: object, pdf_export_service: object,
                 planner: PresentationOutputPlanner, reporter: object,
                 log_writer: object, logger: logging.Logger) -> None:
        self._converter = converter
        self._renderer = pdf_renderer
        self._pdf_export = pdf_export_service
        self._planner = planner
        self._reporter = reporter
        self._log_writer = log_writer
        self._logger = logger

    def run(self, request: PresentationRequest, *, job_id: str, log_file: Path,
            on_event: object, is_cancelled: object) -> PresentationBatchResult:
        started = datetime.now().astimezone()
        clock = monotonic()
        backend = self._converter.get_backend_info(request.options.soffice_path)
        plans = self._planner.plan(request.sources, request.destination,
                                   request.options.selected_overwrite_policy)
        results: list[PresentationResult] = []
        self._log(log_file, f"Presentation export started; backend={backend.message}")
        for index, plan in enumerate(plans, start=1):
            if is_cancelled():  # type: ignore[operator]
                results.extend(PresentationResult(
                    item.source.path, PresentationStatus.CANCELLED,
                    warnings=("Not started because cancellation was requested.",)
                ) for item in plans[index - 1:])
                break
            source = plan.source
            try:
                current = source.path.stat()
                if current.st_size != source.file_size or current.st_mtime_ns != source.modified_ns:
                    raise OSError("Source presentation changed after selection.")
                self._planner.mark_owned(plan)
                self._emit(on_event, PresentationStage.CONVERTING_PDF,
                           f"Converting {source.path.name} to PDF", source.path,
                           index, len(plans), 5, clock)
                pdf_conversion = self._converter.convert_to_pdf(
                    source.path, plan.pdf_dir, request.options,
                    is_cancelled=is_cancelled,
                )
                self._log(
                    log_file,
                    f"LibreOffice result for {source.path}: exit={pdf_conversion.exit_code} "
                    f"stdout={pdf_conversion.stdout[-2000:]} stderr={pdf_conversion.stderr[-2000:]}",
                )
                if not pdf_conversion.success or pdf_conversion.pdf_path is None:
                    status = PresentationStatus.CANCELLED if pdf_conversion.cancelled else PresentationStatus.FAILED
                    results.append(PresentationResult(
                        source.path, status, plan.root,
                        errors=(pdf_conversion.error_message or "PDF conversion failed.",),
                    ))
                    continue
                pdf_path = pdf_conversion.pdf_path
                self._emit(on_event, PresentationStage.DETECTING_PAGES,
                           f"Detecting PDF pages for {source.path.name}", source.path,
                           index, len(plans), 15, clock)
                with self._renderer.open_document(pdf_path) as document:
                    page_count = document.page_count
                if page_count < 1:
                    raise ValueError("Generated PDF contains no pages.")
                warnings: list[str] = []
                if source.slide_count and source.slide_count != page_count:
                    warnings.append(
                        f"PPTX slide count ({source.slide_count}) differs from PDF page count ({page_count})."
                    )
                stat = pdf_path.stat()
                info = PdfDocumentInfo(pdf_path, page_count, stat.st_size, stat.st_mtime_ns)
                pdf_request = PdfConversionRequest(
                    (info,), plan.images_destination, request.options.dpi,
                    request.options.selected_overwrite_policy,
                    request.options.effective_overwrite_policy,
                    StitchingOptions(enabled=request.options.create_stitched_image),
                    PngCompressionOptions(
                        enabled=(
                            request.options.compress_images
                            and request.options.image_format is ImageOutputFormat.PNG
                        )
                    ),
                    request.options.image_format,
                )
                plan.images_destination.mkdir(parents=True, exist_ok=True)

                def pdf_progress(event: object) -> None:
                    fraction = getattr(event, "overall_percent", 0)
                    overall = round(((index - 1) + (0.2 + 0.75 * fraction / 100)) * 100 / len(plans))
                    on_event(PresentationProgress(  # type: ignore[operator]
                        PresentationStage.EXPORTING_IMAGES,
                        getattr(event, "activity", "Exporting PDF pages"), source.path,
                        index, len(plans), overall,
                        getattr(event, "current_page", 0), page_count,
                        getattr(event, "successful_pages", 0),
                        getattr(event, "skipped_pages", 0),
                        getattr(event, "failed_pages", 0),
                        max(0.0, monotonic() - clock),
                    ))

                pdf_batch = self._pdf_export.convert(
                    pdf_request, job_id=f"{job_id}-{index}", log_file=log_file,
                    on_event=pdf_progress, is_cancelled=is_cancelled,
                )
                pdf_result = pdf_batch.pdf_results[0]
                if pdf_result.cancelled_pages or is_cancelled():  # type: ignore[operator]
                    status = PresentationStatus.CANCELLED
                elif pdf_result.failed_pages:
                    status = PresentationStatus.PDF_CREATED_IMAGE_EXPORT_FAILED
                elif pdf_result.skipped_pages:
                    status = PresentationStatus.COMPLETED_WITH_SKIPPED_IMAGES
                elif pdf_result.is_fully_successful:
                    status = PresentationStatus.COMPLETED
                    if warnings or pdf_result.warnings or (
                        pdf_result.stitching.enabled
                        and pdf_result.stitching.status != StitchingStatus.SUCCESS
                    ):
                        status = PresentationStatus.COMPLETED_WITH_WARNINGS
                else:
                    status = PresentationStatus.PDF_CREATED_IMAGE_EXPORT_FAILED
                if not request.options.keep_generated_pdf and pdf_result.is_fully_successful:
                    try:
                        pdf_path.unlink()
                        pdf_path_for_result: Path | None = None
                    except OSError as exc:
                        warnings.append(f"Could not remove intermediate PDF: {exc}")
                        pdf_path_for_result = pdf_path
                else:
                    pdf_path_for_result = pdf_path
                item = PresentationResult(
                    source.path, status, plan.root, pdf_path_for_result,
                    source.slide_count, page_count, pdf_result,
                    warnings=tuple(warnings) + pdf_result.warnings,
                    errors=pdf_result.errors,
                )
                self._emit(on_event, PresentationStage.WRITING_REPORT,
                           f"Writing report for {source.path.name}", source.path,
                           index, len(plans), 98, clock)
                report_path = self._reporter.export(
                    item, plan.reports_dir / f"{plan.safe_stem}_report.json"
                )
                results.append(replace(item, report_path=report_path))
            except Exception as exc:
                self._logger.exception("Presentation export failed for %s", source.path)
                self._log(log_file, f"FAILED {source.path}: {exc}")
                results.append(PresentationResult(
                    source.path, PresentationStatus.FAILED, plan.root,
                    errors=(str(exc) or exc.__class__.__name__,),
                ))
        ended = datetime.now().astimezone()
        batch = PresentationBatchResult(
            job_id, backend, request, tuple(results), started, ended, log_file,
            cancelled=any(item.status == PresentationStatus.CANCELLED for item in results),
        )
        report = self._reporter.export(batch, request.destination / f"pptx-export-report-{job_id}.json")
        self._emit(on_event, PresentationStage.COMPLETE, "Presentation export complete",
                   None, len(results), len(plans), 100, clock)
        return replace(batch, report_path=report)

    @staticmethod
    def _emit(callback: object, stage: PresentationStage, activity: str,
              source: Path | None, index: int, total: int, file_percent: int,
              clock: float) -> None:
        overall = round(((max(1, index) - 1) + file_percent / 100) * 100 / max(1, total))
        callback(PresentationProgress(  # type: ignore[operator]
            stage, activity, source, index, total, min(100, overall),
            elapsed_seconds=max(0.0, monotonic() - clock),
        ))

    def _log(self, path: Path, message: str) -> None:
        try:
            self._log_writer.write_line(path, message)
        except OSError:
            self._logger.exception("Could not write presentation log")
