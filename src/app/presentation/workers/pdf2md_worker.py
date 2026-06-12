"""QThread worker for PDF-to-Markdown conversion and Markdown merge operations."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.application.services.pdf2md_config import MergeConfig, Pdf2MdConfig
from app.application.use_cases.convert_pdfs import ConvertPdfsUseCase
from app.application.use_cases.merge_markdowns import MergeMarkdownsUseCase
from app.domain.errors import DomainError
from app.domain.pdf2md_models import ConversionSummary, MergeResult, Pdf2MdProgressEvent


class ConvertPdfsWorker(QObject):
    """Run PDF-to-Markdown conversion off the main UI thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        use_case: ConvertPdfsUseCase,
        input_text: str,
        output_dir_text: str,
        config: Pdf2MdConfig,
        recursive: bool,
        do_merge: bool,
    ) -> None:
        super().__init__()
        self._use_case = use_case
        self._input_text = input_text
        self._output_dir_text = output_dir_text
        self._config = config
        self._recursive = recursive
        self._do_merge = do_merge

    @pyqtSlot()
    def run(self) -> None:
        try:
            result: ConversionSummary = self._use_case.execute(
                self._input_text,
                self._output_dir_text,
                self._config,
                recursive=self._recursive,
                do_merge=self._do_merge,
                on_event=self.progress.emit,
            )
            self.completed.emit(result)
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()


class MergeMarkdownsWorker(QObject):
    """Run Markdown merge off the main UI thread."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        use_case: MergeMarkdownsUseCase,
        input_dir_text: str,
        output_file_text: str,
        config: MergeConfig,
    ) -> None:
        super().__init__()
        self._use_case = use_case
        self._input_dir_text = input_dir_text
        self._output_file_text = output_file_text
        self._config = config

    @pyqtSlot()
    def run(self) -> None:
        try:
            result: MergeResult = self._use_case.execute(
                self._input_dir_text,
                self._output_file_text,
                self._config,
                on_event=self.progress.emit,
            )
            self.completed.emit(result)
        except DomainError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected error: {exc}")
        finally:
            self.finished.emit()
