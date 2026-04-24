"""Use case for building and executing a reviewed selective copy plan."""

from __future__ import annotations

import logging
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry, CancellationToken
from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import CopyProgressEvent, CopyResult, CopySelection
from app.domain.ports import EventCallback, SelectiveCopyExecutor
from app.infrastructure.logging.log_paths import LogPathStrategy

from .build_copy_plan import BuildCopyPlanUseCase


class ExecuteSelectiveCopyUseCase:
    """Build a copy plan and execute the selected non-duplicate files."""

    def __init__(
        self,
        build_copy_plan: BuildCopyPlanUseCase,
        executor: SelectiveCopyExecutor,
        active_operations: ActiveOperationRegistry,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
    ) -> None:
        self._build_copy_plan = build_copy_plan
        self._executor = executor
        self._active_operations = active_operations
        self._log_paths = log_paths
        self._logger = logger

    def execute(self, selection: CopySelection, on_event: EventCallback) -> CopyResult:
        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path(prefix="selective-copy", job_id=job_id)
        on_event(
            CopyProgressEvent(
                status=JobStatus.BUILDING_COPY_PLAN,
                level=MessageLevel.INFO,
                message="Building the selective copy plan.",
                log_file=log_file,
                job_id=job_id,
            )
        )
        plan = self._build_copy_plan.execute(selection)

        token = CancellationToken()
        operation_id = self._active_operations.activate(token.cancel)
        on_event(
            CopyProgressEvent(
                status=JobStatus.COPYING_SELECTED,
                level=MessageLevel.INFO,
                message="Copying selected non-duplicate files.",
                log_file=log_file,
                job_id=job_id,
                total_items=len(plan.planned_items),
                bytes_total=plan.bytes_to_copy,
                total_folders=len({str(item.source_file.relative_path.parent) for item in plan.copyable_items}) or 1,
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
            "Selective copy %s finished with status=%s copied=%s skipped=%s failed=%s bytes=%s",
            job_id,
            result.status.value,
            result.copied_files,
            result.skipped_files,
            result.failed_files,
            result.bytes_copied,
        )
        return result
