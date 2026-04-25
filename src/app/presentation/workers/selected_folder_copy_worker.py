"""Background worker for selected-folder robocopy sessions."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.execute_selected_folder_copy import ExecuteSelectedFolderCopyUseCase
from app.domain.errors import DomainError, OperationCancelledError
from app.domain.models import SourceFolderItem


class SelectedFolderCopyWorker(QObject):
    """Run selected-folder copy on a background thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    cancelled = pyqtSignal(str)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        execute_selected_folder_copy: ExecuteSelectedFolderCopyUseCase,
        cancel_active_operation: CancelActiveOperationUseCase,
        source_text: str,
        destination_text: str,
        selected_folders: tuple[SourceFolderItem, ...],
    ) -> None:
        super().__init__()
        self._execute_selected_folder_copy = execute_selected_folder_copy
        self._cancel_active_operation = cancel_active_operation
        self._source_text = source_text
        self._destination_text = destination_text
        self._selected_folders = selected_folders

    @pyqtSlot()
    def run(self) -> None:
        try:
            result = self._execute_selected_folder_copy.execute(
                source_text=self._source_text,
                destination_text=self._destination_text,
                selected_folders=self._selected_folders,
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
