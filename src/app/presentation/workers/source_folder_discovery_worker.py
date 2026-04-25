"""Background worker for loading immediate source child folders."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.load_source_child_folders import LoadSourceChildFoldersUseCase
from app.domain.errors import DomainError, OperationCancelledError


class SourceFolderDiscoveryWorker(QObject):
    """Load immediate child folders without blocking the Qt main thread."""

    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, load_source_child_folders: LoadSourceChildFoldersUseCase, source_text: str) -> None:
        super().__init__()
        self._load_source_child_folders = load_source_child_folders
        self._source_text = source_text
        self._cancel_requested = False

    @pyqtSlot()
    def run(self) -> None:
        try:
            folders = self._load_source_child_folders.execute(
                self._source_text,
                is_cancelled=lambda: self._cancel_requested,
            )
            self.completed.emit(folders)
        except OperationCancelledError:
            pass
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()

    @pyqtSlot()
    def request_cancel(self) -> None:
        self._cancel_requested = True
