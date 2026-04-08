"""View model and state mapping for the main desktop window."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import CopyProgressEvent, CopyResult, ScanProgressEvent, ScanResult, ValidationResult


@dataclass(slots=True)
class MainWindowViewState:
    source_feedback: str = "Select a source folder."
    destination_feedback: str = "Select a destination folder."
    status: JobStatus = JobStatus.IDLE
    status_level: MessageLevel = MessageLevel.INFO
    status_message: str = "Select a source and destination folder."
    progress_message: str = "Ready for a new file operation."
    current_item: str = "No file activity yet."
    last_percent: int | None = None
    is_busy: bool = False
    destination_exists: bool = False
    current_log_path: str = "A job log path will appear here when an operation starts."


class MainWindowViewModel:
    """Map application results into renderable UI state."""

    _BUSY_STATUSES = {
        JobStatus.VALIDATING,
        JobStatus.SCANNING,
        JobStatus.RUNNING,
        JobStatus.BUILDING_COPY_PLAN,
        JobStatus.COPYING_SELECTED,
        JobStatus.CANCELLING,
    }

    def __init__(self) -> None:
        self.state = MainWindowViewState()

    def apply_validation(self, validation: ValidationResult) -> None:
        self.state.source_feedback = validation.source.message
        self.state.destination_feedback = validation.destination.message
        self.state.destination_exists = validation.destination_exists

        if self.state.status == JobStatus.IDLE:
            self.state.status_message = (
                "Ready for the selected file operation."
                if validation.can_start
                else "Select a valid source and destination folder."
            )

    def set_status(self, status: JobStatus, message: str, level: MessageLevel, *, percent: int | None = None) -> None:
        self.state.status = status
        self.state.status_level = level
        self.state.status_message = message
        self.state.progress_message = message
        self.state.is_busy = status in self._BUSY_STATUSES
        self.state.last_percent = percent
        if status == JobStatus.CANCELLING:
            self.state.progress_message = "Waiting for the active operation to stop cleanly."

    def apply_copy_event(self, event: CopyProgressEvent) -> None:
        self.state.status = event.status
        self.state.status_level = event.level
        self.state.status_message = event.message
        self.state.progress_message = event.message
        self.state.is_busy = event.status in self._BUSY_STATUSES
        self.state.last_percent = event.percent
        if event.current_item:
            self.state.current_item = event.current_item
        if event.log_file is not None:
            self.state.current_log_path = str(event.log_file)

    def apply_scan_event(self, event: ScanProgressEvent) -> None:
        self.state.status = event.status
        self.state.status_level = event.level
        self.state.status_message = event.message
        self.state.progress_message = event.message
        self.state.is_busy = event.status in self._BUSY_STATUSES
        self.state.last_percent = event.percent
        if event.current_item:
            self.state.current_item = event.current_item
        if event.log_file is not None:
            self.state.current_log_path = str(event.log_file)

    def apply_copy_result(self, result: CopyResult) -> None:
        self.state.status = result.status
        self.state.status_level = result.level
        self.state.status_message = result.summary
        self.state.progress_message = result.summary
        self.state.is_busy = False
        self.state.current_log_path = str(result.log_file)
        self.state.last_percent = 100 if result.status == JobStatus.COMPLETED else None

    def apply_scan_result(self, result: ScanResult) -> None:
        self.state.status = JobStatus.SCAN_COMPLETED
        self.state.status_level = MessageLevel.SUCCESS
        self.state.status_message = (
            f"Duplicate scan completed with {result.summary.non_duplicate_count} non-duplicates, "
            f"{result.summary.duplicate_count} duplicates, and {result.summary.conflict_count} conflicts."
        )
        self.state.progress_message = self.state.status_message
        self.state.current_item = f"Reviewed {result.summary.total_source_files} source files."
        self.state.is_busy = False
        self.state.last_percent = 100

    def apply_cancelled(self, message: str) -> None:
        self.state.status = JobStatus.CANCELLED
        self.state.status_level = MessageLevel.WARNING
        self.state.status_message = message
        self.state.progress_message = message
        self.state.current_item = "Operation cancelled before completion."
        self.state.is_busy = False
        self.state.last_percent = None

    def apply_failed(self, status: JobStatus, message: str) -> None:
        self.state.status = status
        self.state.status_level = MessageLevel.ERROR
        self.state.status_message = message
        self.state.progress_message = message
        self.state.is_busy = False
        self.state.last_percent = None
