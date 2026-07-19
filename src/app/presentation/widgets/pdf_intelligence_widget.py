"""Responsive PDF Intelligence Extractor tab."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.application.services.pdf_intelligence_config import (
    ChunkingSettings,
    OcrSettings,
    OutputSettings,
    PdfIntelligenceConfig,
    ScreenshotSettings,
)
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.domain.enums import MessageLevel, PdfExportOverwritePolicy
from app.domain.pdf_intelligence_models import (
    PdfIntelligenceBatchResult,
    PdfIntelligenceOperation,
    PdfIntelligenceProgress,
    PdfIntelligenceRequest,
    VisualArchiveMode,
)
from app.infrastructure.pdf2md.discovery import discover_pdfs
from app.presentation.models.pdf_intelligence_table_model import PdfIntelligenceTableModel
from app.presentation.widgets.pdf_drop_area import PdfDropArea
from app.presentation.workers.pdf_export_worker import PdfValidationWorker
from app.presentation.workers.pdf_intelligence_worker import PdfIntelligenceWorker


class PdfIntelligenceWidget(QWidget):
    busy_changed = pyqtSignal(bool)

    def __init__(
        self,
        *,
        validate_use_case: ValidatePdfExportFilesUseCase,
        run_use_case: object,
        cancel_active_operation: CancelActiveOperationUseCase,
        report_exporter: object,
        ocr: object,
        logger: logging.Logger | None = None,
    ) -> None:
        super().__init__()
        self._validate_use_case = validate_use_case
        self._run_use_case = run_use_case
        self._cancel_active_operation = cancel_active_operation
        self._report_exporter = report_exporter
        self._ocr = ocr
        self._logger = logger or logging.getLogger(__name__)
        self._model = PdfIntelligenceTableModel()
        self._thread: QThread | None = None
        self._worker: object | None = None
        self._operation: str | None = None
        self._last_result: PdfIntelligenceBatchResult | None = None
        self._destination_writable = False
        self._ocr_available, self._ocr_reason = self._ocr.availability()
        self._build_ui()
        self._connect()
        self._render_state()

    @property
    def is_busy(self) -> bool:
        return self._thread is not None

    def request_cancel(self) -> bool:
        if self._operation not in {"analyze", "extract"}:
            return False
        cancelled = self._cancel_active_operation.execute()
        if cancelled:
            self.cancel_button.setEnabled(False)
            self.activity_label.setText(
                "Cancellation requested; finishing the current safe operation…"
            )
            self._log("Cancellation requested.", MessageLevel.WARNING)
        return cancelled

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        privacy = QLabel("Your PDF files are processed locally and are not uploaded.")
        privacy.setObjectName("sectionLabel")
        privacy.setStyleSheet("color: #8be0b4;")
        layout.addWidget(privacy)
        layout.addWidget(self._input_card())
        layout.addWidget(self._output_card())
        layout.addWidget(self._processing_card())
        layout.addWidget(self._report_card(), stretch=1)

    def _input_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 18, 18, 18)
        title = QLabel("Input PDFs")
        title.setObjectName("sectionLabel")
        box.addWidget(title)
        actions = QHBoxLayout()
        self.add_pdfs_button = QPushButton("Add PDFs")
        self.add_folder_button = QPushButton("Add Folder")
        self.recursive_checkbox = QCheckBox("Recursive")
        self.recursive_checkbox.setChecked(True)
        self.remove_button = QPushButton("Remove Selected")
        self.clear_button = QPushButton("Clear All")
        for widget in (
            self.add_pdfs_button,
            self.add_folder_button,
            self.recursive_checkbox,
            self.remove_button,
            self.clear_button,
        ):
            actions.addWidget(widget)
        actions.addStretch()
        box.addLayout(actions)
        self.drop_area = PdfDropArea()
        box.addWidget(self.drop_area)
        self.file_table = QTableView()
        self.file_table.setModel(self._model)
        self.file_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.file_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.file_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.file_table.horizontalHeader().setStretchLastSection(True)
        self.file_table.setMinimumHeight(190)
        box.addWidget(self.file_table)
        return card

    def _output_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(18, 18, 18, 18)
        grid.addWidget(QLabel("Destination"), 0, 0)
        self.destination_edit = QLineEdit()
        self.destination_edit.setPlaceholderText("Select an existing output directory")
        self.destination_button = QPushButton("Browse…")
        grid.addWidget(self.destination_edit, 0, 1, 1, 4)
        grid.addWidget(self.destination_button, 0, 5)

        self.markdown_checkbox = QCheckBox("Lightweight Markdown")
        self.markdown_checkbox.setChecked(True)
        self.rag_checkbox = QCheckBox("Structured RAG Package")
        self.visual_checkbox = QCheckBox("Visual Archive")
        self.visual_checkbox.setChecked(True)
        self.original_checkbox = QCheckBox("Retain Original PDF")
        self.jsonl_checkbox = QCheckBox("Generate JSONL chunks")
        self.images_checkbox = QCheckBox("Extract images")
        self.images_checkbox.setChecked(True)
        self.tables_checkbox = QCheckBox("Export real tables as CSV")
        self.tables_checkbox.setChecked(True)
        controls = (
            self.markdown_checkbox,
            self.rag_checkbox,
            self.visual_checkbox,
            self.original_checkbox,
            self.jsonl_checkbox,
            self.images_checkbox,
            self.tables_checkbox,
        )
        for index, control in enumerate(controls):
            grid.addWidget(control, 1 + index // 4, index % 4)

        grid.addWidget(QLabel("Screenshot mode"), 3, 0)
        self.screenshot_combo = QComboBox()
        for mode, label in (
            (VisualArchiveMode.DISABLED, "Disabled"),
            (VisualArchiveMode.SCANNED_ONLY, "Scanned only"),
            (VisualArchiveMode.VISUALLY_COMPLEX, "Visually complex"),
            (VisualArchiveMode.ALL_PAGES, "All pages"),
        ):
            self.screenshot_combo.addItem(label, mode)
        self.screenshot_combo.setCurrentIndex(1)
        grid.addWidget(self.screenshot_combo, 3, 1)
        grid.addWidget(QLabel("DPI"), 3, 2)
        self.dpi_combo = QComboBox()
        for dpi in (150, 200, 300):
            self.dpi_combo.addItem(str(dpi), dpi)
        self.dpi_combo.setCurrentIndex(1)
        grid.addWidget(self.dpi_combo, 3, 3)

        self.ocr_checkbox = QCheckBox("Enable OCR")
        self.force_ocr_checkbox = QCheckBox("Force OCR")
        self.ocr_engine_combo = QComboBox()
        self.ocr_engine_combo.addItem("Tesseract", "tesseract")
        self.ocr_languages = QLineEdit("eng+deu")
        self.ocr_checkbox.setEnabled(self._ocr_available)
        self.force_ocr_checkbox.setEnabled(self._ocr_available)
        self.ocr_engine_combo.setEnabled(self._ocr_available)
        self.ocr_languages.setEnabled(self._ocr_available)
        self.ocr_checkbox.setToolTip(
            self._ocr_reason or "Local Tesseract OCR is available."
        )
        grid.addWidget(self.ocr_checkbox, 4, 0)
        grid.addWidget(self.ocr_engine_combo, 4, 1)
        grid.addWidget(QLabel("Languages"), 4, 2)
        grid.addWidget(self.ocr_languages, 4, 3)
        grid.addWidget(self.force_ocr_checkbox, 4, 4)
        return card

    def _processing_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 18, 18, 18)
        actions = QHBoxLayout()
        self.analyze_button = QPushButton("Analyze Only")
        self.extract_button = QPushButton("Extract")
        self.cancel_button = QPushButton("Cancel")
        self.open_output_button = QPushButton("Open Output Folder")
        self.export_report_button = QPushButton("Export Report")
        for widget in (
            self.analyze_button,
            self.extract_button,
            self.cancel_button,
            self.open_output_button,
            self.export_report_button,
        ):
            actions.addWidget(widget)
        actions.addStretch()
        box.addLayout(actions)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.activity_label = QLabel("Ready.")
        self.summary_label = QLabel("No analysis has run yet.")
        box.addWidget(self.progress_bar)
        box.addWidget(self.activity_label)
        box.addWidget(self.summary_label)
        return card

    def _report_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 18, 18, 18)
        box.addWidget(QLabel("Page Classification Preview"))
        self.page_table = QTableWidget(0, 8)
        self.page_table.setHorizontalHeaderLabels(
            (
                "PDF",
                "Page",
                "Class",
                "Text chars",
                "Words",
                "Images",
                "Coverage",
                "Method",
            )
        )
        self.page_table.horizontalHeader().setStretchLastSection(True)
        self.page_table.setMinimumHeight(150)
        box.addWidget(self.page_table)
        box.addWidget(QLabel("Activity Log"))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.document().setMaximumBlockCount(1000)
        self.log_view.setMinimumHeight(120)
        box.addWidget(self.log_view)
        return card

    def _connect(self) -> None:
        self.add_pdfs_button.clicked.connect(self._browse_pdfs)
        self.add_folder_button.clicked.connect(self._browse_folder)
        self.drop_area.paths_dropped.connect(self._validate_paths)
        self.remove_button.clicked.connect(self._remove)
        self.clear_button.clicked.connect(self._clear)
        self.destination_button.clicked.connect(self._browse_destination)
        self.destination_edit.textChanged.connect(self._destination_changed)
        self.analyze_button.clicked.connect(
            lambda: self._start_intelligence(PdfIntelligenceOperation.ANALYZE)
        )
        self.extract_button.clicked.connect(
            lambda: self._start_intelligence(PdfIntelligenceOperation.EXTRACT)
        )
        self.cancel_button.clicked.connect(self.request_cancel)
        self.open_output_button.clicked.connect(self._open_output)
        self.export_report_button.clicked.connect(self._export_report)
        self.file_table.selectionModel().selectionChanged.connect(self._render_state)
        self.rag_checkbox.toggled.connect(self.jsonl_checkbox.setChecked)
        self.ocr_checkbox.toggled.connect(self._render_state)

    def _browse_pdfs(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select PDF Files", "", "PDF files (*.pdf)"
        )
        if paths:
            self._validate_paths(tuple(Path(path) for path in paths))

    def _browse_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select PDF Folder")
        if path:
            self._validate_paths(
                tuple(
                    discover_pdfs(
                        Path(path), recursive=self.recursive_checkbox.isChecked()
                    )
                )
            )

    def _validate_paths(self, paths: object) -> None:
        candidates: list[Path] = []
        for path in tuple(paths):  # type: ignore[arg-type]
            candidate = Path(path)
            if candidate.is_dir():
                candidates.extend(
                    discover_pdfs(
                        candidate, recursive=self.recursive_checkbox.isChecked()
                    )
                )
            else:
                candidates.append(candidate)
        if not candidates:
            self._log("No PDF files were discovered.", MessageLevel.WARNING)
            return
        worker = PdfValidationWorker(
            self._validate_use_case,
            tuple(candidates),
            self._model.source_paths(),
        )
        worker.completed.connect(self._validation_completed)
        self._start_worker(worker, "validation")

    def _validation_completed(self, results: object) -> None:
        valid = tuple(result.info for result in results if result.info is not None)
        self._model.add_documents(valid)
        for result in results:
            if result.info:
                self._log(
                    f"Validated {result.path.name}: {result.info.page_count} pages."
                )
            else:
                self._log(
                    f"Rejected {result.path.name}: {result.error}",
                    MessageLevel.WARNING,
                )

    def _remove(self) -> None:
        self._model.remove_rows(
            [index.row() for index in self.file_table.selectionModel().selectedRows()]
        )
        self._render_state()

    def _clear(self) -> None:
        self._model.clear()
        self.page_table.setRowCount(0)
        self._last_result = None
        self._render_state()

    def _browse_destination(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Select Output Directory", self.destination_edit.text()
        )
        if path:
            self.destination_edit.setText(path)

    def _destination_changed(self) -> None:
        text = self.destination_edit.text().strip()
        path = Path(text) if text else None
        self._destination_writable = bool(path and path.is_dir() and _write_probe(path))
        self._render_state()

    def _build_config(self) -> PdfIntelligenceConfig:
        mode = self.screenshot_combo.currentData()
        if not self.visual_checkbox.isChecked():
            mode = VisualArchiveMode.DISABLED
        chunks = self.jsonl_checkbox.isChecked() or self.rag_checkbox.isChecked()
        return PdfIntelligenceConfig(
            output=OutputSettings(
                markdown=self.markdown_checkbox.isChecked(),
                metadata_json=True,
                jsonl_chunks=chunks,
                extracted_images=self.images_checkbox.isChecked(),
                csv_tables=self.tables_checkbox.isChecked(),
                retain_original_pdf=self.original_checkbox.isChecked(),
            ),
            ocr=OcrSettings(
                enabled=self.ocr_checkbox.isChecked(),
                engine=str(self.ocr_engine_combo.currentData()),
                languages=self.ocr_languages.text().strip() or "eng",
                force_ocr=self.force_ocr_checkbox.isChecked(),
            ),
            screenshots=ScreenshotSettings(
                enabled=mode != VisualArchiveMode.DISABLED,
                mode=mode,
                dpi=int(self.dpi_combo.currentData()),
            ),
            chunking=ChunkingSettings(enabled=chunks),
        )

    def _start_intelligence(self, operation: PdfIntelligenceOperation) -> None:
        try:
            config = self._build_config()
        except ValueError as exc:
            self._show_error("Invalid Configuration", str(exc))
            return
        destination = (
            Path(self.destination_edit.text().strip())
            if self.destination_edit.text().strip()
            else None
        )
        request = PdfIntelligenceRequest(
            sources=self._model.source_infos(),
            destination=destination,
            config=config,
            operation=operation,
            overwrite_policy=PdfExportOverwritePolicy.UNIQUE_FOLDER,
        )
        self._model.reset_progress(
            "Analyzing"
            if operation == PdfIntelligenceOperation.ANALYZE
            else "Extracting"
        )
        self.page_table.setRowCount(0)
        self.progress_bar.setValue(0)
        self._last_result = None
        worker = PdfIntelligenceWorker(self._run_use_case, request)
        worker.progress.connect(self._on_progress)
        worker.completed.connect(self._on_completed)
        self._start_worker(worker, operation.value)

    def _on_progress(self, value: object) -> None:
        if not isinstance(value, PdfIntelligenceProgress):
            return
        self._model.update_progress(value)
        self.progress_bar.setValue(value.overall_percent)
        self.activity_label.setText(value.activity)
        self._log(value.activity, value.level)

    def _on_completed(self, value: object) -> None:
        if not isinstance(value, PdfIntelligenceBatchResult):
            return
        self._last_result = value
        for document in value.documents:
            self._model.apply_result(document)
        self._populate_pages(value)
        self.progress_bar.setValue(100 if not value.cancelled else self.progress_bar.value())
        self.activity_label.setText(f"Finished: {value.status.value}")
        self.summary_label.setText(
            f"{len(value.documents)} PDFs | {value.total_pages} pages | "
            f"{value.failed_pages} failed pages | log: {value.log_file}"
        )
        self._log(self.summary_label.text())

    def _populate_pages(self, result: PdfIntelligenceBatchResult) -> None:
        self.page_table.setRowCount(0)
        for document in result.documents:
            if not document.analysis:
                continue
            for page in document.analysis.pages:
                row = self.page_table.rowCount()
                self.page_table.insertRow(row)
                values = (
                    document.source_pdf.name,
                    page.page_number,
                    page.classification.value,
                    page.direct_text_char_count,
                    page.direct_word_count,
                    page.image_count,
                    f"{page.estimated_image_coverage_ratio:.1%}",
                    page.extraction_method,
                )
                for column, value in enumerate(values):
                    self.page_table.setItem(row, column, QTableWidgetItem(str(value)))

    def _open_output(self) -> None:
        path = Path(self.destination_edit.text().strip())
        if path.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def _export_report(self) -> None:
        if self._last_result is None:
            return
        default = (
            Path(self.destination_edit.text().strip()) / "pdf_intelligence_report.json"
            if self.destination_edit.text().strip()
            else Path("pdf_intelligence_report.json")
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Export PDF Intelligence Report", str(default), "JSON files (*.json)"
        )
        if not path:
            return
        try:
            exported = self._report_exporter.export(self._last_result, Path(path))
            self._log(f"Report exported to {exported}")
        except Exception as exc:
            self._logger.exception("PDF Intelligence report export failed")
            self._show_error("Report Export Failed", str(exc))

    def _start_worker(self, worker: object, operation: str) -> None:
        thread = QThread(self)
        self._thread = thread
        self._worker = worker
        self._operation = operation
        worker.moveToThread(thread)  # type: ignore[attr-defined]
        thread.started.connect(worker.run)  # type: ignore[attr-defined]
        worker.failed.connect(self._worker_failed)  # type: ignore[attr-defined]
        worker.finished.connect(thread.quit)  # type: ignore[attr-defined]
        worker.finished.connect(worker.deleteLater)  # type: ignore[attr-defined]
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._cleanup_worker)
        self.busy_changed.emit(True)
        self._render_state()
        thread.start()

    def _worker_failed(self, message: str) -> None:
        self._logger.error("PDF Intelligence worker failed: %s", message)
        self.activity_label.setText(f"Failed: {message}")
        self._log(message, MessageLevel.ERROR)
        self._show_error("PDF Intelligence Error", message)

    def _cleanup_worker(self) -> None:
        self._worker = None
        self._thread = None
        self._operation = None
        self.busy_changed.emit(False)
        self._render_state()

    def _render_state(self) -> None:
        busy = self.is_busy
        has_files = self._model.rowCount() > 0
        selected = bool(self.file_table.selectionModel().selectedRows())
        for widget in (
            self.add_pdfs_button,
            self.add_folder_button,
            self.recursive_checkbox,
            self.drop_area,
            self.destination_edit,
            self.destination_button,
            self.markdown_checkbox,
            self.rag_checkbox,
            self.visual_checkbox,
            self.original_checkbox,
            self.jsonl_checkbox,
            self.images_checkbox,
            self.tables_checkbox,
            self.screenshot_combo,
            self.dpi_combo,
        ):
            widget.setEnabled(not busy)
        self.ocr_checkbox.setEnabled(not busy and self._ocr_available)
        ocr_controls_enabled = (
            not busy and self._ocr_available and self.ocr_checkbox.isChecked()
        )
        self.force_ocr_checkbox.setEnabled(ocr_controls_enabled)
        self.ocr_engine_combo.setEnabled(ocr_controls_enabled)
        self.ocr_languages.setEnabled(ocr_controls_enabled)
        self.remove_button.setEnabled(not busy and selected)
        self.clear_button.setEnabled(not busy and has_files)
        self.analyze_button.setEnabled(not busy and has_files)
        self.extract_button.setEnabled(
            not busy and has_files and self._destination_writable
        )
        self.cancel_button.setEnabled(
            busy and self._operation in {"analyze", "extract"}
        )
        destination = Path(self.destination_edit.text().strip())
        self.open_output_button.setEnabled(
            not busy and bool(self.destination_edit.text().strip()) and destination.is_dir()
        )
        self.export_report_button.setEnabled(not busy and self._last_result is not None)

    def _log(self, message: str, level: MessageLevel = MessageLevel.INFO) -> None:
        self.log_view.appendPlainText(f"[{level.value.upper()}] {message}")

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)


def _write_probe(directory: Path) -> bool:
    try:
        descriptor, name = tempfile.mkstemp(
            prefix=".pdf-intelligence-write-test-", dir=directory
        )
        os.close(descriptor)
        Path(name).unlink()
        return True
    except OSError:
        return False
