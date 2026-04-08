"""Background worker for duplicate scanning without blocking the UI."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.scan_for_duplicates import ScanForDuplicatesUseCase
from app.domain.enums import DuplicateDetectionMode
from app.domain.errors import DomainError, OperationCancelledError


class DuplicateScanWorker(QObject):
    """Move duplicate-aware scanning off the main UI thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    cancelled = pyqtSignal(str)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        scan_for_duplicates: ScanForDuplicatesUseCase,
        cancel_active_operation: CancelActiveOperationUseCase,
        source_text: str,
        destination_text: str,
        detection_mode: DuplicateDetectionMode,
    ) -> None:
        super().__init__()
        self._scan_for_duplicates = scan_for_duplicates
        self._cancel_active_operation = cancel_active_operation
        self._source_text = source_text
        self._destination_text = destination_text
        self._detection_mode = detection_mode

    @pyqtSlot()
    def run(self) -> None:
        try:
            result = self._scan_for_duplicates.execute(
                source_text=self._source_text,
                destination_text=self._destination_text,
                detection_mode=self._detection_mode,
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
