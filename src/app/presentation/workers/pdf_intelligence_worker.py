"""QThread worker for PDF Intelligence analysis and extraction."""

from __future__ import annotations

from time import monotonic

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.domain.errors import DomainError
from app.domain.pdf_intelligence_models import PdfIntelligenceRequest


class PdfIntelligenceWorker(QObject):
    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, use_case: object, request: PdfIntelligenceRequest) -> None:
        super().__init__()
        self._use_case = use_case
        self._request = request

    @pyqtSlot()
    def run(self) -> None:
        try:
            last_emitted = 0.0

            def emit(event: object) -> None:
                nonlocal last_emitted
                now = monotonic()
                boundary = getattr(event, "current_page", 0) == getattr(
                    event, "current_pdf_pages", -1
                )
                if boundary or now - last_emitted >= 0.075:
                    last_emitted = now
                    self.progress.emit(event)

            self.completed.emit(self._use_case.execute(self._request, emit))
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()
