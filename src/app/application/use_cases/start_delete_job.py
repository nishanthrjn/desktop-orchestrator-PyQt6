"""Use case for validating and starting a new delete job."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import ValidationError
from app.domain.models import DeleteJob, DeleteProfile, DeleteProgressEvent, DeleteRequest, DeleteResult
from app.domain.ports import DeleteEventCallback, DeleteExecutionEngine
from app.infrastructure.logging.log_paths import LogPathStrategy

from .validate_delete_target import ValidateDeleteTargetUseCase


class StartDeleteJobUseCase:
    """Validate delete inputs, prepare the job, and delegate to the delete engine."""

    def __init__(
        self,
        validator: ValidateDeleteTargetUseCase,
        engine: DeleteExecutionEngine,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
        active_operations: ActiveOperationRegistry | None = None,
        default_profile: DeleteProfile | None = None,
    ) -> None:
        self._validator = validator
        self._engine = engine
        self._log_paths = log_paths
        self._logger = logger
        self._active_operations = active_operations or ActiveOperationRegistry()
        self._default_profile = default_profile or DeleteProfile()

    def execute(
        self,
        target_text: str,
        profile: DeleteProfile | None,
        on_event: DeleteEventCallback,
    ) -> DeleteResult:
        on_event(
            DeleteProgressEvent(
                status=JobStatus.VALIDATING,
                level=MessageLevel.INFO,
                message="Validating the selected delete target.",
            )
        )

        validation = self._validator.execute(target_text)
        if not validation.can_start or validation.normalized_target is None:
            error_message = validation.first_error_message() or "The delete job could not be started."
            self._logger.warning("Delete validation failed: %s", error_message)
            raise ValidationError(error_message)

        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path(prefix="delete", job_id=job_id)
        requested_at = datetime.now().astimezone()
        job = DeleteJob(
            job_id=job_id,
            requested_at=requested_at,
            request=DeleteRequest(
                target=validation.normalized_target,
                log_file=log_file,
                profile=profile or self._default_profile,
            ),
        )

        operation_id = self._active_operations.activate(self._engine.cancel)
        self._logger.info("Starting delete job %s for %s", job.job_id, job.request.target)
        on_event(
            DeleteProgressEvent(
                status=JobStatus.DELETING,
                level=MessageLevel.INFO,
                message=(
                    "Launching parallel delete."
                    if job.request.profile.parallel_enabled
                    else "Launching single-thread delete."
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
            "Delete job %s finished with status=%s log=%s",
            result.job_id,
            result.status.value,
            result.log_file,
        )
        return result
