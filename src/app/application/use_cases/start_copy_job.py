"""Use case for validating and starting a new copy job."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import uuid4

from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import CopyExecutionError, ValidationError
from app.domain.models import CopyJob, CopyProfile, CopyProgressEvent, CopyRequest, CopyResult
from app.domain.ports import CopyExecutionEngine, EventCallback, FileSystemGateway
from app.infrastructure.logging.log_paths import LogPathStrategy

from .validate_copy_paths import ValidateCopyPathsUseCase


class StartCopyJobUseCase:
    """Validate user inputs, prepare the job, and delegate execution to the copy engine."""

    def __init__(
        self,
        validator: ValidateCopyPathsUseCase,
        engine: CopyExecutionEngine,
        filesystem: FileSystemGateway,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
        default_profile: CopyProfile | None = None,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._filesystem = filesystem
        self._log_paths = log_paths
        self._logger = logger
        self._default_profile = default_profile or CopyProfile()

    def execute(
        self,
        source_text: str,
        destination_text: str,
        create_destination: bool,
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
            self._logger.warning("Copy job validation failed: %s", error_message)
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
                profile=self._default_profile,
            ),
        )

        self._logger.info(
            "Starting copy job %s from %s to %s",
            job.job_id,
            job.request.source,
            job.request.destination,
        )
        on_event(
            CopyProgressEvent(
                status=JobStatus.RUNNING,
                level=MessageLevel.INFO,
                message="Launching robocopy.",
                log_file=log_file,
                job_id=job.job_id,
            )
        )

        result = self._engine.execute(job, on_event)
        self._logger.info(
            "Copy job %s finished with status=%s exit_code=%s log=%s",
            result.job_id,
            result.status.value,
            result.exit_code,
            result.log_file,
        )
        return result
