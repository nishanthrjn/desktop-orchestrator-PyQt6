"""QThread workers for PDF validation and page export."""

from __future__ import annotations

from pathlib import Path
from time import monotonic

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.use_cases.export_pdf_pages import ExportPdfPagesUseCase
from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.domain.errors import DomainError
from app.domain.pdf_export_models import PdfConversionRequest


class PdfValidationWorker(QObject):
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        use_case: ValidatePdfExportFilesUseCase,
        paths: tuple[Path, ...],
        existing_paths: tuple[Path, ...],
    ) -> None:
        super().__init__()
        self._use_case = use_case
        self._paths = paths
        self._existing_paths = existing_paths

    @pyqtSlot()
    def run(self) -> None:
        try:
            self.completed.emit(self._use_case.execute(self._paths, self._existing_paths))
        except Exception as exc:
            self.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            self.finished.emit()


class PdfExportWorker(QObject):
    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        use_case: ExportPdfPagesUseCase,
        request: PdfConversionRequest,
    ) -> None:
        super().__init__()
        self._use_case = use_case
        self._request = request

    @pyqtSlot()
    def run(self) -> None:
        try:
            last_emitted_at = 0.0

            def emit_throttled(event: object) -> None:
                nonlocal last_emitted_at
                now = monotonic()
                is_file_boundary = (
                    getattr(event, "current_page", 0)
                    == getattr(event, "current_pdf_pages", -1)
                )
                if is_file_boundary or now - last_emitted_at >= 0.075:
                    last_emitted_at = now
                    self.progress.emit(event)

            self.completed.emit(self._use_case.execute(self._request, emit_throttled))
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()
