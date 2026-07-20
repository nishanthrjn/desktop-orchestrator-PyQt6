"""Background worker for notebook analysis and extraction."""

from __future__ import annotations

from time import monotonic

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.domain.errors import DomainError


class JupyterExtractorWorker(QObject):
    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, use_case: object, request: object) -> None:
        super().__init__()
        self._use_case = use_case
        self._request = request

    @pyqtSlot()
    def run(self) -> None:
        try:
            last = 0.0

            def emit(event: object) -> None:
                nonlocal last
                now = monotonic()
                if now - last >= 0.075 or getattr(event, "overall_percent", 0) >= 100:
                    last = now
                    self.progress.emit(event)

            self.completed.emit(self._use_case.execute(self._request, emit))
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()

