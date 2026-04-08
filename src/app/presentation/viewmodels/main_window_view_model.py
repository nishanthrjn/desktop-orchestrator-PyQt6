"""View model and state mapping for the main desktop window."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import CopyProgressEvent, CopyResult, ValidationResult


@dataclass(slots=True)
class MainWindowViewState:
    source_feedback: str = "Select a source folder."
    destination_feedback: str = "Select a destination folder."
    status: JobStatus = JobStatus.IDLE
    status_level: MessageLevel = MessageLevel.INFO
    status_message: str = "Select a source and destination folder."
    progress_message: str = "Ready for a new copy job."
    current_item: str = "No copy activity yet."
    last_percent: int | None = None
    can_start: bool = False
    can_cancel: bool = False
    is_busy: bool = False
    destination_exists: bool = False
    current_log_path: str = "A job log path will appear here when a copy starts."


class MainWindowViewModel:
    """Map application results into renderable UI state."""

    def __init__(self) -> None:
        self.state = MainWindowViewState()

    def apply_validation(self, validation: ValidationResult) -> None:
        self.state.source_feedback = validation.source.message
        self.state.destination_feedback = validation.destination.message
        self.state.destination_exists = validation.destination_exists

        idle_like = self.state.status not in {JobStatus.VALIDATING, JobStatus.RUNNING, JobStatus.CANCELLING}
        self.state.can_start = validation.can_start and idle_like
        self.state.can_cancel = self.state.status == JobStatus.RUNNING

        if self.state.status == JobStatus.IDLE:
            self.state.status_message = (
                "Ready to start the copy job."
                if validation.can_start
                else "Select a valid source and destination folder."
            )

    def set_status(self, status: JobStatus, message: str, level: MessageLevel) -> None:
        self.state.status = status
        self.state.status_level = level
        self.state.status_message = message
        self.state.is_busy = status in {JobStatus.VALIDATING, JobStatus.RUNNING, JobStatus.CANCELLING}
        self.state.can_start = False
        self.state.can_cancel = status == JobStatus.RUNNING

        if status == JobStatus.CANCELLING:
            self.state.progress_message = "Waiting for robocopy to stop cleanly."
        elif status == JobStatus.VALIDATING:
            self.state.progress_message = "Preparing the copy job."

    def apply_event(self, event: CopyProgressEvent) -> None:
        self.state.status = event.status
        self.state.status_level = event.level
        self.state.status_message = event.message
        self.state.progress_message = event.message
        self.state.can_start = False
        self.state.can_cancel = event.status == JobStatus.RUNNING
        self.state.is_busy = event.status in {JobStatus.VALIDATING, JobStatus.RUNNING, JobStatus.CANCELLING}
        if event.percent is not None:
            self.state.last_percent = event.percent
        if event.current_item:
            self.state.current_item = event.current_item
        if event.log_file is not None:
            self.state.current_log_path = str(event.log_file)

    def apply_result(self, result: CopyResult) -> None:
        self.state.status = result.status
        self.state.status_level = result.level
        self.state.status_message = result.summary
        self.state.progress_message = result.summary
        self.state.can_cancel = False
        self.state.is_busy = False
        self.state.current_log_path = str(result.log_file)
