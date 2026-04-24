"""Use case for validating and starting a new direct copy job."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.domain.enums import DirectCopyEngine, JobStatus, MessageLevel
from app.domain.errors import CopyExecutionError, ValidationError
from app.domain.models import CopyJob, CopyProfile, CopyProgressEvent, CopyRequest, CopyResult
from app.domain.ports import CopyExecutionEngine, EventCallback, FileSystemGateway
from app.infrastructure.logging.log_paths import LogPathStrategy

from .validate_paths import ValidatePathsUseCase


class StartCopyJobUseCase:
    """Validate direct-copy inputs, prepare the job, and delegate to robocopy."""

    def __init__(
        self,
        validator: ValidatePathsUseCase,
        engine: CopyExecutionEngine,
        filesystem: FileSystemGateway,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
        active_operations: ActiveOperationRegistry | None = None,
        default_profile: CopyProfile | None = None,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._filesystem = filesystem
        self._log_paths = log_paths
        self._logger = logger
        self._active_operations = active_operations or ActiveOperationRegistry()
        self._default_profile = default_profile or CopyProfile()

    def execute(
        self,
        source_text: str,
        destination_text: str,
        create_destination: bool,
        profile: CopyProfile | None,
        on_event: EventCallback,
    ) -> CopyResult:
        on_event(
            CopyProgressEvent(
                status=JobStatus.VALIDATING,
                level=MessageLevel.INFO,
                message="Validating source and destination paths.",
            )
        )

        validation = self._validator.execute(source_text, destination_text)
        if not validation.can_start or validation.normalized_source is None or validation.normalized_destination is None:
            error_message = validation.first_error_message() or "The copy job could not be started."
            self._logger.warning("Direct copy validation failed: %s", error_message)
            raise ValidationError(error_message)

        source = validation.normalized_source
        destination = validation.normalized_destination

        if not validation.destination_exists:
            if not create_destination:
                raise ValidationError("The destination folder does not exist.")

            on_event(
                CopyProgressEvent(
                    status=JobStatus.VALIDATING,
                    level=MessageLevel.INFO,
                    message=f"Creating destination folder: {destination}",
                )
            )
            try:
                self._filesystem.mkdir(destination)
            except OSError as exc:
                self._logger.exception("Failed to create destination folder %s", destination)
                raise CopyExecutionError(f"Could not create destination folder: {exc}") from exc

        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path(prefix="copy", job_id=job_id)
        requested_at = datetime.now().astimezone()
        job = CopyJob(
            job_id=job_id,
            requested_at=requested_at,
            request=CopyRequest(
                source=source,
                destination=destination,
                log_file=log_file,
                create_destination=create_destination,
                profile=profile or self._default_profile,
            ),
        )

        operation_id = self._active_operations.activate(self._engine.cancel)
        self._logger.info(
            "Starting direct copy job %s from %s to %s",
            job.job_id,
            job.request.source,
            job.request.destination,
        )
        on_event(
            CopyProgressEvent(
                status=JobStatus.RUNNING,
                level=MessageLevel.INFO,
                message=(
                    "Launching parallel folder copy."
                    if job.request.profile.direct_copy_engine == DirectCopyEngine.PARALLEL_FOLDER_COPY
                    else "Launching robocopy."
                ),
                log_file=log_file,
                job_id=job.job_id,
            )
        )

        try:
            result = self._engine.execute(job, on_event)
        finally:
            self._active_operations.clear(operation_id)

        self._logger.info(
            "Direct copy job %s finished with status=%s exit_code=%s log=%s",
            result.job_id,
            result.status.value,
            result.exit_code,
            result.log_file,
        )
        return result
