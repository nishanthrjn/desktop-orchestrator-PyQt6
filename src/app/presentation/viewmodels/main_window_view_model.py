"""View model and state mapping for the main desktop window."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import (
    CopyProgressEvent,
    CopyResult,
    DeleteProgressEvent,
    DeleteResult,
    ScanProgressEvent,
    ScanResult,
    ValidationResult,
)


@dataclass(slots=True)
class MainWindowViewState:
    source_feedback: str = "Select a source folder."
    destination_feedback: str = "Select a destination folder."
    status: JobStatus = JobStatus.IDLE
    status_level: MessageLevel = MessageLevel.INFO
    status_message: str = "Select a source and destination folder."
    progress_message: str = "Ready for a new file operation."
    current_item: str = "No file activity yet."
    current_folder: str = "No folder activity yet."
    last_percent: int | None = None
    file_percent: int | None = None
    folder_percent: int | None = None
    is_busy: bool = False
    destination_exists: bool = False
    current_log_path: str = "A job log path will appear here when an operation starts."
    processed_files: int = 0
    total_files: int | None = None
    processed_folders: int = 0
    total_folders: int | None = None
    item_bytes_processed: int = 0
    item_bytes_total: int | None = None
    folder_bytes_processed: int = 0
    folder_bytes_total: int | None = None
    bytes_processed: int = 0
    bytes_total: int | None = None


class MainWindowViewModel:
    """Map application results into renderable UI state."""

    _BUSY_STATUSES = {
        JobStatus.VALIDATING,
        JobStatus.SCANNING,
        JobStatus.RUNNING,
        JobStatus.DELETING,
        JobStatus.VERIFYING,
        JobStatus.BUILDING_COPY_PLAN,
        JobStatus.COPYING_SELECTED,
        JobStatus.COPYING_SELECTED_FOLDERS,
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
        self.state.file_percent = None
        self.state.folder_percent = None
        if status == JobStatus.CANCELLING:
            self.state.progress_message = "Waiting for the active operation to stop cleanly."

    def apply_copy_event(self, event: CopyProgressEvent) -> None:
        self.state.status = event.status
        self.state.status_level = event.level
        self.state.status_message = event.message
        self.state.progress_message = event.message
        self.state.is_busy = event.status in self._BUSY_STATUSES
        self.state.last_percent = event.percent
        self.state.file_percent = event.file_percent
        self.state.folder_percent = event.folder_percent
        if event.current_item:
            self.state.current_item = event.current_item
        if event.current_folder:
            self.state.current_folder = event.current_folder
        if event.log_file is not None:
            self.state.current_log_path = str(event.log_file)
        if event.processed_items is not None:
            self.state.processed_files = event.processed_items
        if event.total_items is not None:
            self.state.total_files = event.total_items
        if event.processed_folders is not None:
            self.state.processed_folders = event.processed_folders
        if event.total_folders is not None:
            self.state.total_folders = event.total_folders
        self.state.bytes_processed = event.bytes_processed
        self.state.bytes_total = event.bytes_total
        self.state.item_bytes_processed = event.item_bytes_processed
        self.state.item_bytes_total = event.item_bytes_total
        self.state.folder_bytes_processed = event.folder_bytes_processed
        self.state.folder_bytes_total = event.folder_bytes_total

    def apply_delete_event(self, event: DeleteProgressEvent) -> None:
        self.state.status = event.status
        self.state.status_level = event.level
        self.state.status_message = event.message
        self.state.progress_message = event.message
        self.state.is_busy = event.status in self._BUSY_STATUSES
        self.state.last_percent = event.percent
        self.state.file_percent = event.file_percent
        self.state.folder_percent = event.folder_percent
        if event.current_item:
            self.state.current_item = event.current_item
        if event.current_folder:
            self.state.current_folder = event.current_folder
        if event.log_file is not None:
            self.state.current_log_path = str(event.log_file)
        if event.processed_items is not None:
            self.state.processed_files = event.processed_items
        if event.total_items is not None:
            self.state.total_files = event.total_items
        if event.processed_folders is not None:
            self.state.processed_folders = event.processed_folders
        if event.total_folders is not None:
            self.state.total_folders = event.total_folders
        self.state.bytes_processed = event.bytes_processed
        self.state.bytes_total = event.bytes_total
        self.state.item_bytes_processed = event.item_bytes_processed
        self.state.item_bytes_total = event.item_bytes_total
        self.state.folder_bytes_processed = event.folder_bytes_processed
        self.state.folder_bytes_total = event.folder_bytes_total

    def apply_scan_event(self, event: ScanProgressEvent) -> None:
        self.state.status = event.status
        self.state.status_level = event.level
        self.state.status_message = event.message
        self.state.progress_message = event.message
        self.state.is_busy = event.status in self._BUSY_STATUSES
        self.state.last_percent = event.percent
        if event.current_item:
            self.state.current_item = event.current_item
        self.state.current_folder = "Scanning source tree."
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
        self.state.bytes_processed = result.bytes_copied
        if result.status == JobStatus.COMPLETED:
            self.state.file_percent = 100 if self.state.total_files else None
            self.state.folder_percent = 100 if self.state.total_folders else None

    def apply_scan_result(self, result: ScanResult) -> None:
        self.state.status = JobStatus.SCAN_COMPLETED
        self.state.status_level = MessageLevel.SUCCESS
        self.state.status_message = (
            f"Duplicate scan completed with {result.summary.non_duplicate_count} non-duplicates, "
            f"{result.summary.duplicate_count} duplicates, and {result.summary.conflict_count} conflicts."
        )
        self.state.progress_message = self.state.status_message
        self.state.current_item = f"Reviewed {result.summary.total_source_files} source files."
        self.state.current_folder = "Scan completed."
        self.state.is_busy = False
        self.state.last_percent = 100

    def apply_delete_result(self, result: DeleteResult) -> None:
        self.state.status = result.status
        self.state.status_level = result.level
        self.state.status_message = result.summary
        self.state.progress_message = result.summary
        self.state.current_log_path = str(result.log_file)
        self.state.current_item = f"Removed {result.deleted_files} files and {result.deleted_folders} folders."
        self.state.current_folder = "Delete verification completed."
        self.state.is_busy = False
        self.state.last_percent = 100 if result.status == JobStatus.COMPLETED else self.state.last_percent
        self.state.bytes_processed = result.bytes_deleted
        if result.status == JobStatus.COMPLETED:
            self.state.file_percent = 100 if self.state.total_files else None
            self.state.folder_percent = 100 if self.state.total_folders else None

    def apply_cancelled(self, message: str) -> None:
        self.state.status = JobStatus.CANCELLED
        self.state.status_level = MessageLevel.WARNING
        self.state.status_message = message
        self.state.progress_message = message
        self.state.current_item = "Operation cancelled before completion."
        self.state.current_folder = "Operation cancelled."
        self.state.is_busy = False
        self.state.last_percent = None
        self.state.file_percent = None
        self.state.folder_percent = None

    def apply_failed(self, status: JobStatus, message: str) -> None:
        self.state.status = status
        self.state.status_level = MessageLevel.ERROR
        self.state.status_message = message
        self.state.progress_message = message
        self.state.is_busy = False
        self.state.last_percent = None
        self.state.file_percent = None
        self.state.folder_percent = None
