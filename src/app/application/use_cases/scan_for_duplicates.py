"""Use case for staged duplicate detection before selective copy."""

from __future__ import annotations

import logging
from uuid import uuid4

from app.application.services.active_operation_registry import ActiveOperationRegistry, CancellationToken
from app.domain.enums import DuplicateDetectionMode, JobStatus, MessageLevel
from app.domain.errors import DuplicateScanError, ValidationError
from app.domain.models import ScanProgressEvent, ScanResult
from app.domain.ports import DuplicateScanService, ScanEventCallback
from app.infrastructure.logging.log_paths import LogPathStrategy

from .validate_paths import ValidatePathsUseCase


class ScanForDuplicatesUseCase:
    """Validate inputs and orchestrate duplicate scanning in the infrastructure layer."""

    def __init__(
        self,
        validator: ValidatePathsUseCase,
        scanner: DuplicateScanService,
        active_operations: ActiveOperationRegistry,
        log_paths: LogPathStrategy,
        logger: logging.Logger,
    ) -> None:
        self._validator = validator
        self._scanner = scanner
        self._active_operations = active_operations
        self._log_paths = log_paths
        self._logger = logger

    def execute(
        self,
        source_text: str,
        destination_text: str,
        detection_mode: DuplicateDetectionMode,
        on_event: ScanEventCallback,
    ) -> ScanResult:
        on_event(
            ScanProgressEvent(
                status=JobStatus.VALIDATING,
                level=MessageLevel.INFO,
                message="Validating source and destination paths for duplicate-aware scan.",
            )
        )

        validation = self._validator.execute(source_text, destination_text)
        if not validation.can_start or validation.normalized_source is None or validation.normalized_destination is None:
            error_message = validation.first_error_message() or "The duplicate scan could not be started."
            self._logger.warning("Duplicate scan validation failed: %s", error_message)
            raise ValidationError(error_message)

        job_id = uuid4().hex[:8]
        log_file = self._log_paths.create_job_log_path(prefix="scan", job_id=job_id)
        token = CancellationToken()
        operation_id = self._active_operations.activate(token.cancel)

        source = validation.normalized_source
        destination = validation.normalized_destination
        destination_message = (
            f"Scanning source against destination using {detection_mode.value.lower()} matching."
            if validation.destination_exists
            else f"Destination does not exist yet. Scanning source against an empty destination using {detection_mode.value.lower()} matching."
        )
        on_event(
            ScanProgressEvent(
                status=JobStatus.SCANNING,
                level=MessageLevel.INFO,
                message=destination_message,
                log_file=log_file,
                job_id=job_id,
            )
        )

        try:
            result = self._scanner.scan(
                job_id=job_id,
                source_root=source,
                destination_root=destination,
                detection_mode=detection_mode,
                log_file=log_file,
                on_event=on_event,
                is_cancelled=token.is_cancelled,
            )
        except OSError as exc:
            self._logger.exception("Duplicate scan failed for %s -> %s", source, destination)
            raise DuplicateScanError(f"The duplicate scan failed: {exc}") from exc
        finally:
            self._active_operations.clear(operation_id)

        self._logger.info(
            "Duplicate scan %s completed: non_duplicates=%s duplicates=%s conflicts=%s unreadable=%s skipped=%s",
            job_id,
            result.summary.non_duplicate_count,
            result.summary.duplicate_count,
            result.summary.conflict_count,
            result.summary.unreadable_count,
            result.summary.skipped_count,
        )
        on_event(
            ScanProgressEvent(
                status=JobStatus.SCAN_COMPLETED,
                level=MessageLevel.SUCCESS,
                message=(
                    "Duplicate scan completed. "
                    f"{result.summary.non_duplicate_count} non-duplicates, "
                    f"{result.summary.duplicate_count} exact duplicates, "
                    f"{result.summary.conflict_count} conflicts."
                ),
                processed_source_files=result.summary.total_source_files,
                total_destination_files=result.summary.total_destination_files,
                scanned_bytes=result.summary.scanned_bytes,
                percent=100,
                log_file=log_file,
                job_id=job_id,
            )
        )
        return result
