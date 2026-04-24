"""Background worker for folder metadata inspection."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.inspect_folder import InspectFolderUseCase
from app.domain.errors import DomainError, OperationCancelledError


class FolderDetailsWorker(QObject):
    """Inspect a folder tree without blocking the Qt main thread."""

    completed = pyqtSignal(str, object)
    failed = pyqtSignal(str, str)
    finished = pyqtSignal()

    def __init__(self, role: str, path_text: str, inspect_folder: InspectFolderUseCase) -> None:
        super().__init__()
        self._role = role
        self._path_text = path_text
        self._inspect_folder = inspect_folder
        self._cancel_requested = False

    @pyqtSlot()
    def run(self) -> None:
        try:
            details = self._inspect_folder.execute(
                self._path_text,
                is_cancelled=lambda: self._cancel_requested,
            )
            self.completed.emit(self._role, details)
        except OperationCancelledError:
            pass
        except DomainError as exc:
            self.failed.emit(self._role, str(exc))
        except Exception as exc:
            self.failed.emit(self._role, f"Unexpected error: {exc}")
        finally:
            self.finished.emit()

    @pyqtSlot()
    def request_cancel(self) -> None:
        self._cancel_requested = True
