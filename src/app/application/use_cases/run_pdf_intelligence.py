"""Exclusive cancellable PDF Intelligence use case."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app.application.services.active_operation_registry import (
    ActiveOperationRegistry,
    CancellationToken,
)
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError
from app.domain.pdf_intelligence_models import (
    PdfIntelligenceBatchResult,
    PdfIntelligenceOperation,
    PdfIntelligenceRequest,
)
from app.infrastructure.logging.log_paths import LogPathStrategy


class RunPdfIntelligenceUseCase:
    def __init__(
        self,
        *,
        service: object,
        active_operations: ActiveOperationRegistry,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
    ) -> None:
        self._service = service
        self._active_operations = active_operations
        self._log_paths = log_paths
        self._logger = logger

    def execute(
        self, request: PdfIntelligenceRequest, on_event: object
    ) -> PdfIntelligenceBatchResult:
        self._validate(request)
        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path("pdf-intelligence", job_id)
        token = CancellationToken()
        operation_id = self._active_operations.activate(token.cancel)
        try:
            return self._service.run(
                request,
                job_id=job_id,
                log_file=log_file,
                on_event=on_event,
                is_cancelled=token.is_cancelled,
            )
        finally:
            self._active_operations.clear(operation_id)

    @staticmethod
    def _validate(request: PdfIntelligenceRequest) -> None:
        if not request.sources:
            raise DomainError("Select at least one valid PDF.")
        if not getattr(request.config, "enabled", True):
            raise DomainError("PDF Intelligence is disabled by configuration.")
        if request.overwrite_policy == PdfExportOverwritePolicy.ASK:
            raise DomainError("Resolve the Ask overwrite policy before extraction.")
        if request.operation == PdfIntelligenceOperation.EXTRACT:
            if request.destination is None:
                raise DomainError("Select a destination folder.")
            destination = Path(request.destination)
            if not destination.exists() or not destination.is_dir():
                raise DomainError("Select an existing destination folder.")
            try:
                descriptor, name = tempfile.mkstemp(
                    prefix=".pdf-intelligence-write-test-", dir=destination
                )
                os.close(descriptor)
                Path(name).unlink()
            except OSError as exc:
                raise DomainError(f"The destination folder is not writable: {exc}") from exc
