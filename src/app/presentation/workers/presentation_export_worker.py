"""QThread workers for PPTX validation and conversion."""

from __future__ import annotations

from time import monotonic
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.domain.errors import DomainError
from app.infrastructure.presentation_export.validation import validate_pptx


class PresentationValidationWorker(QObject):
    completed = pyqtSignal(object); finished = pyqtSignal(); failed = pyqtSignal(str)
    def __init__(self, paths: tuple[object, ...], existing: tuple[object, ...]) -> None:
        super().__init__(); self._paths = paths; self._existing = {str(item).lower() for item in existing}
    @pyqtSlot()
    def run(self) -> None:
        results = []
        try:
            for path in self._paths:
                if str(path.resolve()).lower() in self._existing:
                    continue
                try: results.append((path, validate_pptx(path), None))
                except ValueError as exc: results.append((path, None, str(exc)))
            self.completed.emit(tuple(results))
        except Exception as exc: self.failed.emit(str(exc))
        finally: self.finished.emit()


class PresentationExportWorker(QObject):
    progress = pyqtSignal(object); completed = pyqtSignal(object); failed = pyqtSignal(str); finished = pyqtSignal()
    def __init__(self, use_case: object, request: object) -> None:
        super().__init__(); self._use_case = use_case; self._request = request
    @pyqtSlot()
    def run(self) -> None:
        try:
            last = 0.0
            def emit(event: object) -> None:
                nonlocal last
                now = monotonic()
                if now - last >= .075 or getattr(event, "overall_percent", 0) >= 100:
                    last = now; self.progress.emit(event)
            self.completed.emit(self._use_case.execute(self._request, emit))
        except DomainError as exc: self.failed.emit(str(exc))
        except Exception as exc: self.failed.emit(f"Unexpected error: {exc}")
        finally: self.finished.emit()


class PresentationBackendWorker(QObject):
    completed = pyqtSignal(object); failed = pyqtSignal(str); finished = pyqtSignal()

    def __init__(self, detector: object, configured_path: object | None) -> None:
        super().__init__(); self._detector = detector; self._configured_path = configured_path

    @pyqtSlot()
    def run(self) -> None:
        try: self.completed.emit(self._detector.detect(self._configured_path))
        except Exception as exc: self.failed.emit(f"Backend detection failed: {exc}")
        finally: self.finished.emit()
