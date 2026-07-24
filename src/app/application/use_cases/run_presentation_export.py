"""Exclusive presentation export use case."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry, CancellationToken
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError
from app.domain.presentation_export_models import PresentationRequest
from app.infrastructure.logging.log_paths import LogPathStrategy


class RunPresentationExportUseCase:
    def __init__(self, service: object, active_operations: ActiveOperationRegistry,
                 log_paths: LogPathStrategy, logger: logging.Logger) -> None:
        self._service, self._active, self._logs, self._logger = (
            service, active_operations, log_paths, logger
        )

    def execute(self, request: PresentationRequest, on_event: object):
        self._validate(request)
        token = CancellationToken()
        operation_id = self._active.activate(token.cancel)
        job_id = uuid4().hex[:8]
        log_file = self._logs.create_job_log_path("pptx-export", job_id)
        try:
            return self._service.run(request, job_id=job_id, log_file=log_file,
                                     on_event=on_event, is_cancelled=token.is_cancelled)
        finally:
            self._active.clear(operation_id)

    @staticmethod
    def _validate(request: PresentationRequest) -> None:
        if not request.sources:
            raise DomainError("Select at least one valid PPTX file.")
        if request.options.dpi not in {150, 200, 300}:
            raise DomainError("DPI must be 150, 200, or 300.")
        if request.options.effective_overwrite_policy == PdfExportOverwritePolicy.ASK:
            raise DomainError("Resolve the Ask overwrite policy before conversion.")
        selected = request.options.selected_overwrite_policy
        effective = request.options.effective_overwrite_policy
        if selected != PdfExportOverwritePolicy.ASK and selected != effective:
            raise DomainError("Effective overwrite policy must match the selected policy.")
        if not request.destination.is_dir():
            raise DomainError("Select an existing destination folder.")
        try:
            descriptor, name = tempfile.mkstemp(prefix=".pptx-write-test-", dir=request.destination)
            os.close(descriptor)
            Path(name).unlink()
        except OSError as exc:
            raise DomainError(f"Destination is not writable: {exc}") from exc
