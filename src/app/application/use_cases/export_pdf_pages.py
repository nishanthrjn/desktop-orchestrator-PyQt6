"""Use case for exclusive, cancellable PDF page image export."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry, CancellationToken
from app.application.services.pdf_export_service import PdfExportEventCallback, PdfExportService
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import PdfExportError
from app.domain.pdf_export_models import BatchConversionResult, PdfConversionRequest
from app.infrastructure.logging.log_paths import LogPathStrategy


class ExportPdfPagesUseCase:
    """Validate a request, own cancellation, and delegate sequential export."""

    def __init__(
        self,
        service: PdfExportService,
        active_operations: ActiveOperationRegistry,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
    ) -> None:
        self._service = service
        self._active_operations = active_operations
        self._log_paths = log_paths
        self._logger = logger

    def execute(
        self,
        request: PdfConversionRequest,
        on_event: PdfExportEventCallback,
    ) -> BatchConversionResult:
        self._validate_request(request)
        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path("pdf-export", job_id)
        token = CancellationToken()
        operation_id = self._active_operations.activate(token.cancel)
        try:
            return self._service.convert(
                request,
                job_id=job_id,
                log_file=log_file,
                on_event=on_event,
                is_cancelled=token.is_cancelled,
            )
        finally:
            self._active_operations.clear(operation_id)

    @staticmethod
    def _validate_request(request: PdfConversionRequest) -> None:
        if not request.sources:
            raise PdfExportError("Select at least one valid PDF.")
        if request.dpi not in {150, 200, 300}:
            raise PdfExportError("DPI must be 150, 200, or 300.")
        if request.effective_overwrite_policy == PdfExportOverwritePolicy.ASK:
            raise PdfExportError("The overwrite decision must be resolved before conversion starts.")
        allowed_effective_policies = {
            PdfExportOverwritePolicy.ASK: {
                PdfExportOverwritePolicy.OVERWRITE,
                PdfExportOverwritePolicy.SKIP,
            },
            PdfExportOverwritePolicy.OVERWRITE: {PdfExportOverwritePolicy.OVERWRITE},
            PdfExportOverwritePolicy.SKIP: {PdfExportOverwritePolicy.SKIP},
            PdfExportOverwritePolicy.UNIQUE_FOLDER: {PdfExportOverwritePolicy.UNIQUE_FOLDER},
        }
        if request.effective_overwrite_policy not in allowed_effective_policies[
            request.selected_overwrite_policy
        ]:
            raise PdfExportError("The effective overwrite policy does not match the selected policy.")

        destination = Path(request.destination)
        if not destination.exists() or not destination.is_dir():
            raise PdfExportError("Select an existing destination folder.")
        try:
            descriptor, probe_name = tempfile.mkstemp(prefix=".pdf-export-write-test-", dir=destination)
            os.close(descriptor)
            Path(probe_name).unlink()
        except OSError as exc:
            raise PdfExportError(f"The destination folder is not writable: {exc}") from exc
