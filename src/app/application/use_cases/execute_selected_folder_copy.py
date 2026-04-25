"""Use case for building and executing a selected-folder robocopy session."""

from __future__ import annotations

import logging
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry, CancellationToken
from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import ValidationError
from app.domain.models import CopyProgressEvent, CopyResult, SourceFolderItem
from app.domain.ports import EventCallback, SelectedFolderCopyExecutor
from app.infrastructure.logging.log_paths import LogPathStrategy

from .build_selected_folder_copy_plan import BuildSelectedFolderCopyPlanUseCase
from .validate_paths import ValidatePathsUseCase


class ExecuteSelectedFolderCopyUseCase:
    """Validate inputs, build the selected-folder plan, and run robocopy jobs sequentially."""

    def __init__(
        self,
        validator: ValidatePathsUseCase,
        build_copy_plan: BuildSelectedFolderCopyPlanUseCase,
        executor: SelectedFolderCopyExecutor,
        active_operations: ActiveOperationRegistry,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
    ) -> None:
        self._validator = validator
        self._build_copy_plan = build_copy_plan
        self._executor = executor
        self._active_operations = active_operations
        self._log_paths = log_paths
        self._logger = logger

    def execute(
        self,
        source_text: str,
        destination_text: str,
        selected_folders: tuple[SourceFolderItem, ...],
        on_event: EventCallback,
    ) -> CopyResult:
        on_event(
            CopyProgressEvent(
                status=JobStatus.VALIDATING,
                level=MessageLevel.INFO,
                message="Validating source and destination folders for selected-folder copy.",
            )
        )

        validation = self._validator.execute(source_text, destination_text)
        if not validation.can_start or validation.normalized_source is None or validation.normalized_destination is None:
            raise ValidationError(validation.first_error_message() or "The selected-folder copy could not be started.")
        if not validation.destination_exists:
            raise ValidationError("The destination folder must already exist before copying selected folders.")

        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path(prefix="selected-folders", job_id=job_id)
        on_event(
            CopyProgressEvent(
                status=JobStatus.BUILDING_COPY_PLAN,
                level=MessageLevel.INFO,
                message="Building the selected-folder copy plan.",
                log_file=log_file,
                job_id=job_id,
            )
        )

        plan = self._build_copy_plan.execute(
            source_root=validation.normalized_source,
            destination_root=validation.normalized_destination,
            selected_folders=selected_folders,
        )

        token = CancellationToken()
        operation_id = self._active_operations.activate(token.cancel)
        on_event(
            CopyProgressEvent(
                status=JobStatus.COPYING_SELECTED_FOLDERS,
                level=MessageLevel.INFO,
                message=f"Copying {plan.total_folder_count} selected folder(s) with robocopy.",
                log_file=log_file,
                job_id=job_id,
                total_items=plan.total_folder_count,
                total_folders=plan.total_folder_count,
            )
        )

        try:
            result = self._executor.execute(
                job_id=job_id,
                plan=plan,
                log_file=log_file,
                on_event=on_event,
                is_cancelled=token.is_cancelled,
            )
        finally:
            self._active_operations.clear(operation_id)

        self._logger.info(
            "Selected-folder copy %s finished with status=%s completed=%s failed=%s cancelled=%s skipped=%s",
            job_id,
            result.status.value,
            result.completed_folders,
            result.failed_folders,
            result.cancelled_folders,
            result.skipped_folders,
        )
        return result
