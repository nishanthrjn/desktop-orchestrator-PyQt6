"""Background worker for selective copy without blocking the UI."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.execute_selective_copy import ExecuteSelectiveCopyUseCase
from app.domain.errors import DomainError, OperationCancelledError
from app.domain.models import CopySelection


class SelectiveCopyWorker(QObject):
    """Move selective copy execution off the main UI thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    cancelled = pyqtSignal(str)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        execute_selective_copy: ExecuteSelectiveCopyUseCase,
        cancel_active_operation: CancelActiveOperationUseCase,
        selection: CopySelection,
    ) -> None:
        super().__init__()
        self._execute_selective_copy = execute_selective_copy
        self._cancel_active_operation = cancel_active_operation
        self._selection = selection

    @pyqtSlot()
    def run(self) -> None:
        try:
            result = self._execute_selective_copy.execute(selection=self._selection, on_event=self.progress.emit)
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
