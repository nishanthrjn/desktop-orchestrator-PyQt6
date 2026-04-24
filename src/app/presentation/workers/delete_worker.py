"""Background worker for delete jobs without blocking the UI."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.start_delete_job import StartDeleteJobUseCase
from app.domain.errors import DomainError, OperationCancelledError
from app.domain.models import DeleteProfile


class DeleteWorker(QObject):
    """Move long-running delete execution off the main UI thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    cancelled = pyqtSignal(str)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        start_delete_job: StartDeleteJobUseCase,
        cancel_active_operation: CancelActiveOperationUseCase,
        target_text: str,
        profile: DeleteProfile,
    ) -> None:
        super().__init__()
        self._start_delete_job = start_delete_job
        self._cancel_active_operation = cancel_active_operation
        self._target_text = target_text
        self._profile = profile

    @pyqtSlot()
    def run(self) -> None:
        try:
            result = self._start_delete_job.execute(
                target_text=self._target_text,
                profile=self._profile,
                on_event=self.progress.emit,
            )
            self.completed.emit(result)
        except OperationCancelledError as exc:
            self.cancelled.emit(str(exc))
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()

    @pyqtSlot()
    def request_cancel(self) -> None:
        self._cancel_active_operation.execute()
