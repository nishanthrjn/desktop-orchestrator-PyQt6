"""Sequential PDF-to-PNG orchestration with strict page reconciliation."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from time import monotonic

from app.application.services.pdf_export_file_naming import (
    OutputPathPlanner,
    PlannedPdfOutput,
    ensure_source_marker,
)
from app.application.services.page_ledger import reconcile_page_ledger
from app.domain.enums import (
    MessageLevel,
    PdfBatchStatus,
    PdfExportOverwritePolicy,
    PdfFileStatus,
    PdfPageStatus,
    StitchingStatus,
)
from app.domain.pdf_export_models import (
    BatchConversionResult,
    PageConversionResult,
    PdfConversionRequest,
    PdfConversionResult,
    PdfDocumentInfo,
    PdfExportProgress,
    RenderedPage,
    StitchingOptions,
    StitchingResult,
)
from app.domain.ports import PageImageStitcherPort, PageImageWriter, PdfPageRenderer
from app.infrastructure.logging.operation_log_writer import OperationLogWriter

PdfExportEventCallback = Callable[[PdfExportProgress], None]
CancellationCheck = Callable[[], bool]


class PdfExportService:
    """Render PDFs one at a time and account for every expected page."""

    def __init__(
        self,
        renderer: PdfPageRenderer,
        writer: PageImageWriter,
        output_planner: OutputPathPlanner,
        log_writer: OperationLogWriter,
        logger: logging.Logger,
        stitcher: PageImageStitcherPort | None = None,
    ) -> None:
        self._renderer = renderer
        self._writer = writer
        self._output_planner = output_planner
        self._log_writer = log_writer
        self._logger = logger
        self._stitcher = stitcher

    def convert(
        self,
        request: PdfConversionRequest,
        *,
        job_id: str,
        log_file: Path,
        on_event: PdfExportEventCallback,
        is_cancelled: CancellationCheck,
    ) -> BatchConversionResult:
        started_at = datetime.now().astimezone()
        started_clock = monotonic()
        plans = self._output_planner.plan(
            request.sources,
            request.destination,
            request.selected_overwrite_policy,
            request.image_format,
        )
        total_pages = sum(source.page_count for source in request.sources)
        pdf_results: list[PdfConversionResult] = []
        aggregate_warnings: list[str] = []
        aggregate_errors: list[str] = []
        self._write_log(
            log_file,
            f"PDF export started: destination={request.destination} dpi={request.dpi} "
            f"selected_policy={request.selected_overwrite_policy.value} "
            f"effective_policy={request.effective_overwrite_policy.value}",
        )

        for pdf_index, plan in enumerate(plans, start=1):
            if is_cancelled():
                result = self._cancelled_result(
                    plan.source, plan.output_directory, request.stitching
                )
            else:
                result, total_pages = self._convert_pdf(
                    plan,
                    request,
                    pdf_index,
                    len(plans),
                    total_pages,
                    pdf_results,
                    started_clock,
                    log_file,
                    on_event,
                    is_cancelled,
                )
            pdf_results.append(result)
            aggregate_warnings.extend(result.warnings)
            aggregate_errors.extend(result.errors)

        ended_at = datetime.now().astimezone()
        status = _derive_batch_status(pdf_results, aggregate_warnings)
        result = BatchConversionResult(
            job_id=job_id,
            status=status,
            request=request,
            pdf_results=tuple(pdf_results),
            started_at=started_at,
            ended_at=ended_at,
            log_file=log_file,
            warnings=tuple(aggregate_warnings),
            errors=tuple(aggregate_errors),
        )
        self._write_log(
            log_file,
            f"PDF export finished: status={status.value} success={result.successful_pages} "
            f"skipped={result.skipped_pages} failed={result.failed_pages} "
            f"cancelled={result.cancelled_pages}",
        )
        return result

    def _convert_pdf(
        self,
        plan: PlannedPdfOutput,
        request: PdfConversionRequest,
        pdf_index: int,
        total_pdfs: int,
        total_pages: int,
        previous_results: list[PdfConversionResult],
        started_clock: float,
        log_file: Path,
        on_event: PdfExportEventCallback,
        is_cancelled: CancellationCheck,
    ) -> tuple[PdfConversionResult, int]:
        source = plan.source
        pdf_started = datetime.now().astimezone()
        page_results: list[PageConversionResult] = []
        warnings: list[str] = []
        errors: list[str] = []
        declared_page_count = source.page_count
        fatal_open_error = False

        try:
            if request.selected_overwrite_policy == PdfExportOverwritePolicy.UNIQUE_FOLDER:
                plan.output_directory.mkdir(parents=True, exist_ok=False)
            else:
                plan.output_directory.mkdir(parents=True, exist_ok=True)
            resolved_output = plan.output_directory.resolve()
            resolved_destination = request.destination.resolve()
            if resolved_output != resolved_destination and resolved_destination not in resolved_output.parents:
                raise OSError("The planned output folder escaped the selected destination.")
            ensure_source_marker(plan.output_directory, source.path)
        except Exception as exc:
            message = f"Could not create output folder {plan.output_directory}: {exc}"
            errors.append(message)
            fatal_open_error = True
            page_results.extend(_failed_pages(source.path, declared_page_count, exc, message))
            self._write_log(log_file, message)
            failed_result = _reconcile_pdf_result(
                source,
                plan.output_directory,
                declared_page_count,
                page_results,
                pdf_started,
                warnings,
                errors,
                fatal_open_error=True,
            )
            if request.stitching.enabled:
                warning = "Stitched image skipped because page export was incomplete."
                failed_result = replace(
                    failed_result,
                    warnings=failed_result.warnings + (warning,),
                    stitching=StitchingResult(
                        True, StitchingStatus.SKIPPED_DUE_TO_PAGE_FAILURES,
                        page_spacing_px=request.stitching.page_spacing_px,
                        normalized_page_widths=(
                            request.stitching.normalize_page_widths
                        ),
                        warnings=(warning,),
                    ),
                )
            return failed_result, total_pages

        try:
            current_stat = source.path.stat()
            if current_stat.st_size != source.file_size or current_stat.st_mtime_ns != source.modified_ns:
                warning = "Source PDF changed after selection; conversion-time page count is authoritative."
                warnings.append(warning)
                self._write_log(log_file, f"{source.path}: {warning}")

            with self._renderer.open_document(source.path) as document:
                declared_page_count = document.page_count
                if declared_page_count < 1:
                    raise ValueError("The PDF contains no pages.")
                if declared_page_count != source.page_count:
                    total_pages += declared_page_count - source.page_count
                    warning = (
                        f"Page count changed after validation: {source.page_count} -> "
                        f"{declared_page_count}."
                    )
                    warnings.append(warning)
                    self._write_log(log_file, f"{source.path}: {warning}")

                self._write_log(
                    log_file,
                    f"PDF started: source={source.path} pages={declared_page_count} "
                    f"output={plan.output_directory}",
                )
                for page_number in range(1, declared_page_count + 1):
                    if is_cancelled():
                        page_results.extend(
                            _cancelled_pages(source.path, page_number, declared_page_count)
                        )
                        break
                    output_path = plan.page_path(page_number, declared_page_count)
                    page_results.append(
                        self._convert_page(
                            source.path,
                            document,
                            page_number,
                            declared_page_count,
                            output_path,
                            request,
                            log_file,
                        )
                    )
                    self._emit_progress(
                        source=source,
                        pdf_index=pdf_index,
                        total_pdfs=total_pdfs,
                        page_number=page_number,
                        declared_page_count=declared_page_count,
                        total_pages=total_pages,
                        previous_results=previous_results,
                        current_page_results=page_results,
                        started_clock=started_clock,
                        on_event=on_event,
                    )
        except Exception as exc:
            fatal_open_error = not page_results
            message = f"Could not process {source.path.name}: {exc}"
            errors.append(message)
            self._logger.exception("PDF export failed for %s", source.path)
            self._write_log(log_file, message)
            recorded = {item.page_number for item in page_results}
            for page_number in range(1, declared_page_count + 1):
                if page_number not in recorded:
                    page_results.append(
                        PageConversionResult(
                            pdf_path=source.path,
                            page_number=page_number,
                            status=PdfPageStatus.FAILED,
                            error_type=exc.__class__.__name__,
                            error_message=str(exc),
                        )
                    )

        result = _reconcile_pdf_result(
            source,
            plan.output_directory,
            declared_page_count,
            page_results,
            pdf_started,
            warnings,
            errors,
            fatal_open_error=fatal_open_error,
        )
        result = self._apply_stitching(
            result=result,
            plan=plan,
            request=request,
            pdf_index=pdf_index,
            total_pdfs=total_pdfs,
            total_pages=total_pages,
            previous_results=previous_results,
            started_clock=started_clock,
            log_file=log_file,
            on_event=on_event,
            is_cancelled=is_cancelled,
        )
        self._write_log(
            log_file,
            f"PDF finished: source={source.path} status={result.status.value} "
            f"success={result.successful_pages} skipped={result.skipped_pages} "
            f"failed={result.failed_pages} cancelled={result.cancelled_pages}",
        )
        return result, total_pages

    def _apply_stitching(
        self, *, result: PdfConversionResult, plan: PlannedPdfOutput,
        request: PdfConversionRequest, pdf_index: int, total_pdfs: int,
        total_pages: int, previous_results: list[PdfConversionResult],
        started_clock: float, log_file: Path, on_event: PdfExportEventCallback,
        is_cancelled: CancellationCheck,
    ) -> PdfConversionResult:
        options = request.stitching
        if not options.enabled:
            return result
        if is_cancelled():
            stitching = StitchingResult(
                True, StitchingStatus.CANCELLED,
                page_spacing_px=options.page_spacing_px,
                normalized_page_widths=options.normalize_page_widths,
                error_message="Stitching was cancelled.",
            )
            return replace(result, stitching=stitching)
        if not result.is_fully_successful:
            warning = "Stitched image skipped because page export was incomplete."
            self._write_log(log_file, f"{result.source_pdf}: {warning}")
            stitching = StitchingResult(
                True, StitchingStatus.SKIPPED_DUE_TO_PAGE_FAILURES,
                page_spacing_px=options.page_spacing_px,
                normalized_page_widths=options.normalize_page_widths,
                warnings=(warning,),
            )
            return replace(
                result, stitching=stitching,
                warnings=result.warnings + (warning,),
            )
        if self._stitcher is None:
            message = "Stitching service is unavailable."
            stitching = StitchingResult(
                True, StitchingStatus.FAILED,
                page_spacing_px=options.page_spacing_px,
                normalized_page_widths=options.normalize_page_widths,
                error_message=message,
            )
            return replace(
                result, stitching=stitching,
                warnings=result.warnings + (message,),
            )
        ordered_paths = tuple(
            page.output_path
            for page in result.page_results
            if page.status == PdfPageStatus.SUCCESS and page.output_path is not None
        )
        self._write_log(
            log_file, f"Preparing stitched image for {result.source_pdf.name}"
        )

        def progress(message: str, current: int, count: int) -> None:
            all_pages = [
                page for pdf in previous_results for page in pdf.page_results
            ] + list(result.page_results)
            on_event(PdfExportProgress(
                level=MessageLevel.INFO,
                activity=f"{message}: {result.source_pdf.name}",
                current_pdf=result.source_pdf,
                current_pdf_index=pdf_index,
                total_pdfs=total_pdfs,
                current_page=min(current, count),
                current_pdf_pages=count,
                processed_pages=len(all_pages),
                total_pages=total_pages,
                completed_pdfs=len(previous_results),
                successful_pages=sum(
                    item.status == PdfPageStatus.SUCCESS for item in all_pages
                ),
                skipped_pages=sum(
                    item.status == PdfPageStatus.SKIPPED for item in all_pages
                ),
                failed_pages=sum(
                    item.status == PdfPageStatus.FAILED for item in all_pages
                ),
                current_pdf_successful_pages=result.successful_pages,
                current_pdf_skipped_pages=result.skipped_pages,
                current_pdf_failed_pages=result.failed_pages,
                elapsed_seconds=max(0.0, monotonic() - started_clock),
                file_status=PdfFileStatus.CONVERTING,
            ))

        progress("Preparing stitched image", 0, len(ordered_paths))
        stitched_format = options.resolved_image_format(request.image_format)
        stitched_path = plan.stitched_path(stitched_format)
        stitching = self._stitcher.stitch_pages(
            ordered_paths, stitched_path, options,
            request.effective_overwrite_policy,
            compression=request.compression,
            image_format=request.image_format,
            output_format=stitched_format,
            progress_callback=progress, is_cancelled=is_cancelled,
        )
        extra_warnings = list(stitching.warnings)
        for warning in stitching.warnings:
            self._write_log(
                log_file, f"Stitching warning for {result.source_pdf}: {warning}"
            )
        if stitching.status == StitchingStatus.SUCCESS:
            self._write_log(log_file, f"Saved stitched image: {stitching.output_path}")
        elif stitching.status == StitchingStatus.SKIPPED_EXISTING:
            self._write_log(log_file, f"Skipped existing stitched image: {stitched_path}")
        elif stitching.status == StitchingStatus.CANCELLED:
            self._write_log(log_file, f"Stitching cancelled: {result.source_pdf}")
        elif stitching.status == StitchingStatus.FAILED:
            message = f"Stitched image failed: {stitching.error_message or 'unknown error'}"
            extra_warnings.append(message)
            self._write_log(log_file, f"{result.source_pdf}: {message}")
        return replace(
            result, stitching=stitching,
            warnings=result.warnings + tuple(extra_warnings),
        )

    def _convert_page(
        self,
        source_pdf: Path,
        document: object,
        page_number: int,
        declared_page_count: int,
        output_path: Path,
        request: PdfConversionRequest,
        log_file: Path,
    ) -> PageConversionResult:
        policy = request.effective_overwrite_policy
        if policy == PdfExportOverwritePolicy.SKIP and output_path.exists():
            self._write_log(log_file, f"Skipped existing page: {output_path}")
            return PageConversionResult(
                pdf_path=source_pdf,
                page_number=page_number,
                status=PdfPageStatus.SKIPPED,
                output_path=output_path,
                byte_size=output_path.stat().st_size if output_path.is_file() else 0,
            )

        rendered: RenderedPage | None = None
        try:
            rendered = document.render_page(page_number - 1, request.dpi)
            byte_size = self._writer.write_png(
                rendered,
                output_path,
                overwrite=policy == PdfExportOverwritePolicy.OVERWRITE,
                compression=request.compression,
                image_format=request.image_format,
            )
            if not output_path.exists() or byte_size <= 0:
                raise OSError("Output verification failed after writing.")
            return PageConversionResult(
                pdf_path=source_pdf,
                page_number=page_number,
                status=PdfPageStatus.SUCCESS,
                output_path=output_path,
                byte_size=byte_size,
            )
        except FileExistsError as exc:
            status = (
                PdfPageStatus.SKIPPED
                if policy == PdfExportOverwritePolicy.SKIP
                else PdfPageStatus.FAILED
            )
            message = "Output appeared during conversion and was not overwritten."
            self._write_log(log_file, f"Page {page_number} {status.value.lower()}: {message}")
            return PageConversionResult(
                pdf_path=source_pdf,
                page_number=page_number,
                status=status,
                output_path=output_path,
                byte_size=output_path.stat().st_size if output_path.is_file() else 0,
                error_type=exc.__class__.__name__ if status == PdfPageStatus.FAILED else None,
                error_message=message if status == PdfPageStatus.FAILED else None,
            )
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            self._logger.exception(
                "PDF page export failed: source=%s page=%s output=%s",
                source_pdf,
                page_number,
                output_path,
            )
            self._write_log(
                log_file,
                f"Page failed: source={source_pdf} page={page_number} "
                f"type={exc.__class__.__name__} message={message}",
            )
            return PageConversionResult(
                pdf_path=source_pdf,
                page_number=page_number,
                status=PdfPageStatus.FAILED,
                output_path=output_path,
                error_type=exc.__class__.__name__,
                error_message=message,
            )
        finally:
            if rendered is not None:
                close = getattr(rendered.payload, "close", None)
                if callable(close):
                    close()

    @staticmethod
    def _emit_progress(
        *,
        source: PdfDocumentInfo,
        pdf_index: int,
        total_pdfs: int,
        page_number: int,
        declared_page_count: int,
        total_pages: int,
        previous_results: list[PdfConversionResult],
        current_page_results: list[PageConversionResult],
        started_clock: float,
        on_event: PdfExportEventCallback,
    ) -> None:
        all_pages = [
            page
            for pdf_result in previous_results
            for page in pdf_result.page_results
        ] + current_page_results
        on_event(
            PdfExportProgress(
                level=MessageLevel.INFO,
                activity=f"Rendering {source.path.name}: page {page_number} of {declared_page_count}",
                current_pdf=source.path,
                current_pdf_index=pdf_index,
                total_pdfs=total_pdfs,
                current_page=page_number,
                current_pdf_pages=declared_page_count,
                processed_pages=len(all_pages),
                total_pages=total_pages,
                completed_pdfs=len(previous_results),
                successful_pages=sum(item.status == PdfPageStatus.SUCCESS for item in all_pages),
                skipped_pages=sum(item.status == PdfPageStatus.SKIPPED for item in all_pages),
                failed_pages=sum(item.status == PdfPageStatus.FAILED for item in all_pages),
                current_pdf_successful_pages=sum(
                    item.status == PdfPageStatus.SUCCESS for item in current_page_results
                ),
                current_pdf_skipped_pages=sum(
                    item.status == PdfPageStatus.SKIPPED for item in current_page_results
                ),
                current_pdf_failed_pages=sum(
                    item.status == PdfPageStatus.FAILED for item in current_page_results
                ),
                elapsed_seconds=max(0.0, monotonic() - started_clock),
                file_status=PdfFileStatus.CONVERTING,
            )
        )

    def _cancelled_result(
        self, source: PdfDocumentInfo, output_directory: Path,
        stitching_options: StitchingOptions,
    ) -> PdfConversionResult:
        now = datetime.now().astimezone()
        return PdfConversionResult(
            source_pdf=source.path,
            output_directory=output_directory,
            validated_page_count=source.page_count,
            declared_page_count=source.page_count,
            status=PdfFileStatus.CANCELLED,
            page_results=tuple(_cancelled_pages(source.path, 1, source.page_count)),
            started_at=now,
            ended_at=now,
            warnings=("Not started because batch cancellation was requested.",),
            stitching=(
                StitchingResult(
                    True, StitchingStatus.CANCELLED,
                    page_spacing_px=stitching_options.page_spacing_px,
                    normalized_page_widths=stitching_options.normalize_page_widths,
                    error_message="Stitching was cancelled before it started.",
                )
                if stitching_options.enabled
                else StitchingResult(False, StitchingStatus.NOT_REQUESTED)
            ),
        )

    def _write_log(self, log_file: Path, message: str) -> None:
        try:
            self._log_writer.write_line(log_file, message)
        except OSError:
            self._logger.exception("Could not write PDF export job log %s", log_file)


def _reconcile_pdf_result(
    source: PdfDocumentInfo,
    output_directory: Path,
    declared_page_count: int,
    page_results: list[PageConversionResult],
    started_at: datetime,
    warnings: list[str],
    errors: list[str],
    *,
    fatal_open_error: bool,
) -> PdfConversionResult:
    reconciliation_fault = False
    ledger = reconcile_page_ledger(
        page_results,
        declared_page_count,
        page_number=lambda item: item.page_number,
        failure_record=lambda page_number, message: PageConversionResult(
                pdf_path=source.path,
                page_number=page_number,
                status=PdfPageStatus.FAILED,
                error_type="ReconciliationError",
                error_message=message,
            ),
    )
    by_page = {item.page_number: item for item in ledger.records}
    if ledger.errors:
        reconciliation_fault = True
        errors.extend(ledger.errors)

    for page_number, item in tuple(by_page.items()):
        if item.status != PdfPageStatus.SUCCESS:
            continue
        if (
            item.output_path is None
            or not item.output_path.exists()
            or not item.output_path.is_file()
            or item.output_path.stat().st_size <= 0
        ):
            reconciliation_fault = True
            message = f"Successful page {page_number} has no non-empty output file."
            errors.append(message)
            by_page[page_number] = PageConversionResult(
                pdf_path=source.path,
                page_number=page_number,
                status=PdfPageStatus.FAILED,
                output_path=item.output_path,
                error_type="ReconciliationError",
                error_message=message,
            )

    ordered = tuple(by_page[number] for number in range(1, declared_page_count + 1))
    failed_count = sum(item.status == PdfPageStatus.FAILED for item in ordered)
    skipped_count = sum(item.status == PdfPageStatus.SKIPPED for item in ordered)
    cancelled_count = sum(item.status == PdfPageStatus.CANCELLED for item in ordered)
    success_count = sum(item.status == PdfPageStatus.SUCCESS for item in ordered)

    if cancelled_count:
        status = PdfFileStatus.CANCELLED
    elif fatal_open_error or reconciliation_fault:
        status = PdfFileStatus.FAILED
    elif failed_count:
        status = PdfFileStatus.COMPLETED_WITH_FAILED_PAGES
    elif skipped_count:
        status = PdfFileStatus.COMPLETED_WITH_SKIPPED_PAGES
    elif success_count == declared_page_count and declared_page_count > 0:
        status = PdfFileStatus.COMPLETED
    else:
        status = PdfFileStatus.FAILED
        errors.append("PDF result did not satisfy the success reconciliation invariant.")

    for item in ordered:
        if item.status == PdfPageStatus.FAILED:
            detail = item.error_message or "Unknown page failure."
            summary = f"Page {item.page_number} failed: {detail}"
            if summary not in errors:
                errors.append(summary)
        elif item.status == PdfPageStatus.SKIPPED:
            summary = f"Page {item.page_number} was skipped."
            if summary not in warnings:
                warnings.append(summary)

    return PdfConversionResult(
        source_pdf=source.path,
        output_directory=output_directory,
        validated_page_count=source.page_count,
        declared_page_count=declared_page_count,
        status=status,
        page_results=ordered,
        started_at=started_at,
        ended_at=datetime.now().astimezone(),
        warnings=tuple(warnings),
        errors=tuple(errors),
    )


def _failed_pages(
    pdf_path: Path,
    page_count: int,
    exc: Exception,
    message: str,
) -> list[PageConversionResult]:
    return [
        PageConversionResult(
            pdf_path=pdf_path,
            page_number=page_number,
            status=PdfPageStatus.FAILED,
            error_type=exc.__class__.__name__,
            error_message=message,
        )
        for page_number in range(1, page_count + 1)
    ]


def _cancelled_pages(pdf_path: Path, first_page: int, page_count: int) -> list[PageConversionResult]:
    return [
        PageConversionResult(
            pdf_path=pdf_path,
            page_number=page_number,
            status=PdfPageStatus.CANCELLED,
            error_type="Cancelled",
            error_message="Page was not processed because cancellation was requested.",
        )
        for page_number in range(first_page, page_count + 1)
    ]


def _derive_batch_status(
    results: list[PdfConversionResult],
    warnings: list[str],
) -> PdfBatchStatus:
    if any(
        result.stitching.status == StitchingStatus.CANCELLED for result in results
    ):
        return PdfBatchStatus.CANCELLED
    if any(result.status == PdfFileStatus.CANCELLED for result in results):
        return PdfBatchStatus.CANCELLED
    failed_pages = sum(result.failed_pages for result in results)
    successful_pages = sum(result.successful_pages for result in results)
    skipped_pages = sum(result.skipped_pages for result in results)
    if results and failed_pages and successful_pages == 0 and skipped_pages == 0:
        return PdfBatchStatus.FAILED_COMPLETELY
    if failed_pages:
        return PdfBatchStatus.COMPLETED_WITH_FAILED_PAGES
    if skipped_pages or warnings:
        return PdfBatchStatus.COMPLETED_WITH_WARNINGS
    if results and all(result.is_fully_successful for result in results):
        return PdfBatchStatus.COMPLETED_SUCCESSFULLY
    return PdfBatchStatus.FAILED_COMPLETELY
