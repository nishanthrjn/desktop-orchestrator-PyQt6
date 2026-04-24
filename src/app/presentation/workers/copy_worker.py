"""Background worker for running copy jobs without blocking the UI."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.cancel_copy_job import CancelCopyJobUseCase
from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.domain.errors import DomainError
from app.domain.models import CopyProfile


class CopyWorker(QObject):
    """Move long-running copy execution off the main UI thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        start_copy_job: StartCopyJobUseCase,
        cancel_copy_job: CancelCopyJobUseCase,
        source_text: str,
        destination_text: str,
        create_destination: bool,
        profile: CopyProfile,
    ) -> None:
        super().__init__()
        self._start_copy_job = start_copy_job
        self._cancel_copy_job = cancel_copy_job
        self._source_text = source_text
        self._destination_text = destination_text
        self._create_destination = create_destination
        self._profile = profile

    @pyqtSlot()
    def run(self) -> None:
        try:
            result = self._start_copy_job.execute(
                source_text=self._source_text,
                destination_text=self._destination_text,
                create_destination=self._create_destination,
                profile=self._profile,
                on_event=self.progress.emit,
            )
            self.completed.emit(result)
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()

    @pyqtSlot()
    def request_cancel(self) -> None:
        self._cancel_copy_job.execute()
