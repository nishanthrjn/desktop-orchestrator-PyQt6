"""Responsive Jupyter Notebook Content Extractor tab."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QTableView, QVBoxLayout, QWidget,
)

from app.application.services.jupyter_extractor_config import (
    JupyterExtractorConfig, NotebookChunkingSettings, NotebookContentSettings,
    NotebookOutputSettings,
)
from app.domain.jupyter_extractor_models import (
    BatchNotebookExtractionResult, NotebookExtractionRequest, NotebookOperation,
    NotebookProgress,
)
from app.infrastructure.jupyter_extractor.discovery import discover_notebooks
from app.presentation.models.jupyter_extractor_table_model import JupyterExtractorTableModel
from app.presentation.widgets.pdf_drop_area import LocalFileDropArea
from app.presentation.workers.jupyter_extractor_worker import JupyterExtractorWorker


class JupyterNotebookExtractorWidget(QWidget):
    busy_changed = pyqtSignal(bool)

    def __init__(self, *, run_use_case: object, cancel_active_operation: object,
                 report_exporter: object, logger: logging.Logger) -> None:
        super().__init__()
        self._run_use_case = run_use_case
        self._cancel = cancel_active_operation
        self._reporter = report_exporter
        self._logger = logger
        self._model = JupyterExtractorTableModel()
        self._thread: QThread | None = None
        self._worker: object | None = None
        self._last_result: BatchNotebookExtractionResult | None = None
        self._build_ui()
        self._connect()
        self._render()

    @property
    def is_busy(self) -> bool:
        return self._thread is not None

    def request_cancel(self) -> bool:
        if not self.is_busy:
            return False
        requested = self._cancel.execute()
        if requested:
            self.activity_label.setText("Cancellation requested; finishing the current safe write.")
        return requested

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        title = QLabel("Jupyter Notebook Content Extractor")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        privacy = QLabel(
            "Notebook files are processed locally, are never uploaded, and their code is never executed."
        )
        privacy.setStyleSheet("color: #8be0b4;")
        layout.addWidget(privacy)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Add Notebooks")
        self.folder_button = QPushButton("Add Folder")
        self.recursive_checkbox = QCheckBox("Recursive")
        self.recursive_checkbox.setChecked(True)
        self.remove_button = QPushButton("Remove Selected")
        self.clear_button = QPushButton("Clear All")
        for widget in (self.add_button, self.folder_button, self.recursive_checkbox,
                       self.remove_button, self.clear_button):
            buttons.addWidget(widget)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.drop_area = LocalFileDropArea("Drop .ipynb files or folders here",
                                           "notebookDropArea")
        layout.addWidget(self.drop_area)
        self.table = QTableView()
        self.table.setModel(self._model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(180)
        layout.addWidget(self.table)

        output = QFrame()
        output.setObjectName("card")
        form = QFormLayout(output)
        destination_row = QHBoxLayout()
        self.destination_edit = QLineEdit()
        self.destination_button = QPushButton("Browse")
        destination_row.addWidget(self.destination_edit)
        destination_row.addWidget(self.destination_button)
        form.addRow("Destination", destination_row)
        self.output_name_edit = QLineEdit("notebook_extraction_output")
        form.addRow("Output folder name", self.output_name_edit)
        options = QHBoxLayout()
        self.separate_checkbox = self._checked("Separate Markdown", True)
        self.combined_checkbox = self._checked("Combined Markdown", True)
        self.metadata_checkbox = self._checked("Metadata JSON", True)
        self.jsonl_checkbox = self._checked("JSONL chunks", False)
        self.images_checkbox = self._checked("Extract images", True)
        for widget in (self.separate_checkbox, self.combined_checkbox,
                       self.metadata_checkbox, self.jsonl_checkbox, self.images_checkbox):
            options.addWidget(widget)
        form.addRow("Outputs", options)
        content = QHBoxLayout()
        self.code_checkbox = self._checked("Code cells", True)
        self.outputs_checkbox = self._checked("Outputs", True)
        self.errors_checkbox = self._checked("Error outputs", True)
        self.counts_checkbox = self._checked("Execution counts", False)
        self.raw_metadata_checkbox = self._checked("Raw metadata", False)
        for widget in (self.code_checkbox, self.outputs_checkbox, self.errors_checkbox,
                       self.counts_checkbox, self.raw_metadata_checkbox):
            content.addWidget(widget)
        form.addRow("Content", content)
        layout.addWidget(output)

        actions = QHBoxLayout()
        self.analyze_button = QPushButton("Analyze")
        self.extract_button = QPushButton("Extract")
        self.cancel_button = QPushButton("Cancel")
        self.open_button = QPushButton("Open Output Folder")
        self.report_button = QPushButton("Export Report")
        for widget in (self.analyze_button, self.extract_button, self.cancel_button,
                       self.open_button, self.report_button):
            actions.addWidget(widget)
        actions.addStretch()
        layout.addLayout(actions)
        self.progress = QProgressBar()
        layout.addWidget(self.progress)
        self.activity_label = QLabel("Ready")
        self.summary_label = QLabel("")
        layout.addWidget(self.activity_label)
        layout.addWidget(self.summary_label)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(130)
        layout.addWidget(self.log)

    @staticmethod
    def _checked(text: str, checked: bool) -> QCheckBox:
        value = QCheckBox(text)
        value.setChecked(checked)
        return value

    def _connect(self) -> None:
        self.add_button.clicked.connect(self._add_files)
        self.folder_button.clicked.connect(self._add_folder)
        self.drop_area.paths_dropped.connect(self._add_paths)
        self.remove_button.clicked.connect(
            lambda: self._model.remove_rows(
                [index.row() for index in self.table.selectionModel().selectedRows()]
            )
        )
        self.clear_button.clicked.connect(self._clear)
        self.destination_button.clicked.connect(self._browse_destination)
        self.analyze_button.clicked.connect(
            lambda: self._start(NotebookOperation.ANALYZE)
        )
        self.extract_button.clicked.connect(
            lambda: self._start(NotebookOperation.EXTRACT)
        )
        self.cancel_button.clicked.connect(self.request_cancel)
        self.open_button.clicked.connect(self._open_output)
        self.report_button.clicked.connect(self._export_report)
        self.table.selectionModel().selectionChanged.connect(lambda: self._render())
        self.destination_edit.textChanged.connect(lambda: self._render())

    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select Jupyter Notebooks", "", "Jupyter notebooks (*.ipynb)"
        )
        self._add_paths(tuple(Path(path) for path in paths))

    def _add_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Notebook Folder")
        if path:
            self._add_paths((Path(path),))

    def _add_paths(self, paths: object) -> None:
        discovered: list[Path] = []
        for path in tuple(paths):
            candidate = Path(path)
            discovered.extend(
                discover_notebooks(candidate, recursive=self.recursive_checkbox.isChecked())
                if candidate.is_dir() else [candidate]
            )
        added = self._model.add_paths(tuple(discovered))
        self.log.appendPlainText(f"Added {len(added)} notebook(s); duplicates were ignored.")
        self._render()

    def _clear(self) -> None:
        self._model.clear()
        self._last_result = None
        self._render()

    def _browse_destination(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Select Output Directory", self.destination_edit.text()
        )
        if path:
            self.destination_edit.setText(path)

    def _config(self) -> JupyterExtractorConfig:
        output = NotebookOutputSettings(
            separate_markdown=self.separate_checkbox.isChecked(),
            combined_markdown=self.combined_checkbox.isChecked(),
            metadata_json=self.metadata_checkbox.isChecked(),
            jsonl_chunks=self.jsonl_checkbox.isChecked(),
            extract_images=self.images_checkbox.isChecked(),
            output_folder_name=self.output_name_edit.text().strip(),
        )
        content = NotebookContentSettings(
            include_code_cells=self.code_checkbox.isChecked(),
            include_outputs=self.outputs_checkbox.isChecked(),
            include_error_outputs=self.errors_checkbox.isChecked(),
            include_execution_counts=self.counts_checkbox.isChecked(),
            include_raw_metadata=self.raw_metadata_checkbox.isChecked(),
        )
        return JupyterExtractorConfig(
            output=output, content=content,
            chunking=NotebookChunkingSettings(enabled=self.jsonl_checkbox.isChecked()),
        )

    def _start(self, operation: NotebookOperation) -> None:
        try:
            config = self._config()
        except ValueError as exc:
            QMessageBox.critical(self, "Invalid Configuration", str(exc))
            return
        destination = Path(self.destination_edit.text().strip()) if self.destination_edit.text().strip() else None
        request = NotebookExtractionRequest(
            self._model.sources(), destination, config, operation
        )
        worker = JupyterExtractorWorker(self._run_use_case, request)
        worker.progress.connect(self._progressed)
        worker.completed.connect(self._completed)
        worker.failed.connect(self._failed)
        self._start_worker(worker)

    def _start_worker(self, worker: object) -> None:
        thread = QThread(self)
        self._thread, self._worker = thread, worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._cleanup)
        self.busy_changed.emit(True)
        self._render()
        thread.start()

    def _progressed(self, event: object) -> None:
        if not isinstance(event, NotebookProgress):
            return
        self.progress.setValue(event.overall_percent)
        self.activity_label.setText(event.activity)
        self._model.set_progress(
            event.current_notebook,
            event.phase.value.replace("_", " ").title(),
            event.notebook_percent,
        )
        self.log.appendPlainText(event.activity)

    def _completed(self, result: object) -> None:
        if not isinstance(result, BatchNotebookExtractionResult):
            return
        self._last_result = result
        for item in result.notebooks:
            self._model.apply_result(item)
        self.progress.setValue(100 if not result.cancelled else self.progress.value())
        self.activity_label.setText(f"Finished: {result.status.value}")
        self.summary_label.setText(
            f"{len(result.notebooks)} notebooks | {result.total_cells} cells | "
            f"output: {result.output_folder or 'analyze only'} | log: {result.log_file}"
        )

    def _failed(self, message: str) -> None:
        self._logger.error("Notebook extractor worker failed: %s", message)
        self.activity_label.setText(f"Failed: {message}")
        self.log.appendPlainText(f"[ERROR] {message}")
        QMessageBox.critical(self, "Notebook Extraction Error", message)

    def _cleanup(self) -> None:
        self._thread = None
        self._worker = None
        self.busy_changed.emit(False)
        self._render()

    def _open_output(self) -> None:
        path = self._last_result.output_folder if self._last_result else None
        if path and path.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def _export_report(self) -> None:
        if not self._last_result:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Notebook Extraction Report",
            "notebook_extraction_report.json", "JSON files (*.json)"
        )
        if path:
            try:
                self._reporter.export(self._last_result, Path(path))
            except OSError as exc:
                QMessageBox.critical(self, "Report Export Failed", str(exc))

    def _render(self) -> None:
        busy = self.is_busy
        has_sources = self._model.rowCount() > 0
        selected = bool(self.table.selectionModel().selectedRows())
        destination = Path(self.destination_edit.text().strip()) if self.destination_edit.text().strip() else None
        writable = bool(destination and destination.is_dir())
        for widget in (self.add_button, self.folder_button, self.recursive_checkbox,
                       self.drop_area, self.clear_button, self.destination_edit,
                       self.destination_button, self.output_name_edit,
                       self.separate_checkbox, self.combined_checkbox,
                       self.metadata_checkbox, self.jsonl_checkbox,
                       self.images_checkbox, self.code_checkbox,
                       self.outputs_checkbox, self.errors_checkbox,
                       self.counts_checkbox, self.raw_metadata_checkbox):
            widget.setEnabled(not busy)
        self.remove_button.setEnabled(not busy and selected)
        self.clear_button.setEnabled(not busy and has_sources)
        self.analyze_button.setEnabled(not busy and has_sources)
        self.extract_button.setEnabled(not busy and has_sources and writable)
        self.cancel_button.setEnabled(busy)
        self.open_button.setEnabled(
            not busy and bool(self._last_result and self._last_result.output_folder)
        )
        self.report_button.setEnabled(not busy and self._last_result is not None)
