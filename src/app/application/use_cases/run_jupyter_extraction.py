"""Validate and run one exclusive notebook extraction operation."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry, CancellationToken
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError
from app.domain.jupyter_extractor_models import NotebookExtractionRequest
from app.infrastructure.logging.log_paths import LogPathStrategy


class RunJupyterExtractionUseCase:
    def __init__(self, *, service: object, active_operations: ActiveOperationRegistry,
                 log_paths: LogPathStrategy, logger: logging.Logger) -> None:
        self._service = service
        self._active = active_operations
        self._log_paths = log_paths
        self._logger = logger

    def execute(self, request: NotebookExtractionRequest, on_event: object):
        self._validate(request)
        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path("jupyter-extractor", job_id)
        token = CancellationToken()
        operation_id = self._active.activate(token.cancel)
        try:
            return self._service.run(
                request, job_id=job_id, log_file=log_file,
                on_event=on_event, is_cancelled=token.is_cancelled,
            )
        finally:
            self._active.clear(operation_id)

    @staticmethod
    def _validate(request: NotebookExtractionRequest) -> None:
        if not request.sources:
            raise DomainError("Select at least one valid Jupyter notebook.")
        if not request.config.enable:
            raise DomainError("Jupyter Notebook Content Extractor is disabled.")
        if request.config.safety.overwrite_policy == PdfExportOverwritePolicy.ASK:
            raise DomainError("Resolve the Ask overwrite policy before extraction.")
        if request.operation.value != "extract":
            return
        if request.destination is None or not request.destination.is_dir():
            raise DomainError("Select an existing destination folder.")
        try:
            descriptor, name = tempfile.mkstemp(
                prefix=".jupyter-extractor-write-test-", dir=request.destination
            )
            os.close(descriptor)
            Path(name).unlink()
        except OSError as exc:
            raise DomainError(f"The destination folder is not writable: {exc}") from exc

