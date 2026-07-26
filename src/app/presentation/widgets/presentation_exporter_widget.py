"""Responsive PPTX to PDF/Image Exporter tab."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QTableView, QVBoxLayout, QWidget,
)

from app.domain.enums import PdfExportOverwritePolicy
from app.domain.presentation_export_models import (
    PresentationBatchResult, PresentationOptions, PresentationProgress, PresentationRequest,
)
from app.domain.pdf_export_models import ImageOutputFormat
from app.presentation.models.presentation_export_table_model import PresentationExportTableModel
from app.presentation.widgets.pdf_drop_area import LocalFileDropArea
from app.presentation.workers.presentation_export_worker import (
    PresentationBackendWorker, PresentationExportWorker, PresentationValidationWorker,
)


class PresentationExporterWidget(QWidget):
    busy_changed = pyqtSignal(bool)
    def __init__(self, *, run_use_case: object, cancel_use_case: object, detector: object,
                 planner: object, reporter: object, logger: logging.Logger) -> None:
        super().__init__(); self._run = run_use_case; self._cancel = cancel_use_case
        self._detector = detector; self._planner = planner; self._reporter = reporter
        self._logger = logger; self._model = PresentationExportTableModel()
        self._thread = None; self._worker = None; self._operation = None; self._last_result = None
        self._backend_info = None
        self._build(); self._connect(); self._refresh_backend(); self._render()

    @property
    def is_busy(self) -> bool: return self._thread is not None

    def request_cancel(self) -> bool:
        if self._operation != "convert": return False
        result = self._cancel.execute()
        if result: self.activity.setText("Cancellation requested; stopping safely…")
        return result

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("PPTX to PDF/Image Exporter"))
        privacy = QLabel("Your PowerPoint and PDF files are processed locally and are not uploaded.")
        privacy.setStyleSheet("color: #8be0b4;"); layout.addWidget(privacy)
        row = QHBoxLayout(); self.add = QPushButton("Add PPTX"); self.remove = QPushButton("Remove Selected"); self.clear = QPushButton("Clear All")
        for item in (self.add, self.remove, self.clear): row.addWidget(item)
        row.addStretch(); layout.addLayout(row)
        self.drop = LocalFileDropArea("Drop .pptx files here", "pptxDropArea"); layout.addWidget(self.drop)
        self.table = QTableView(); self.table.setModel(self._model); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents); self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch); self.table.setMinimumHeight(190); layout.addWidget(self.table)
        form = QFormLayout(); destrow = QHBoxLayout(); self.destination = QLineEdit(); self.browse_dest = QPushButton("Browse"); self.open_dest = QPushButton("Open Destination"); destrow.addWidget(self.destination); destrow.addWidget(self.browse_dest); destrow.addWidget(self.open_dest); form.addRow("Destination", destrow)
        options = QHBoxLayout(); self.dpi = QComboBox(); [self.dpi.addItem(str(value), value) for value in (150, 200, 300)]; self.dpi.setCurrentIndex(1); self.policy = QComboBox(); [self.policy.addItem(item.value, item) for item in PdfExportOverwritePolicy]; self.format = QComboBox(); [self.format.addItem(item.value, item) for item in ImageOutputFormat]; self.keep_pdf = QCheckBox("Keep generated PDF"); self.keep_pdf.setChecked(True); self.compress = QCheckBox("Compress PNG images"); self.compress.setToolTip("Maximum lossless PNG compression; smaller files, slower encoding."); self.stitch = QCheckBox("Create stitched image per presentation")
        for item in (self.dpi, self.policy, self.format, self.keep_pdf, self.compress, self.stitch): options.addWidget(item)
        form.addRow("Options", options)
        backendrow = QHBoxLayout(); self.backend = QLabel(); self.soffice = QLineEdit(); self.soffice.setPlaceholderText("Optional soffice.exe path"); self.browse_soffice = QPushButton("Browse LibreOffice"); self.test_backend = QPushButton("Test Backend"); backendrow.addWidget(self.soffice); backendrow.addWidget(self.browse_soffice); backendrow.addWidget(self.test_backend); form.addRow(self.backend, backendrow); layout.addLayout(form)
        actions = QHBoxLayout(); self.convert = QPushButton("Convert"); self.cancel = QPushButton("Cancel"); self.export_report = QPushButton("Export Report")
        for item in (self.convert, self.cancel, self.export_report): actions.addWidget(item)
        actions.addStretch(); layout.addLayout(actions)
        self.progress = QProgressBar(); self.activity = QLabel("Ready"); self.summary = QLabel(""); self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(140)
        for item in (self.progress, self.activity, self.summary, self.log): layout.addWidget(item)

    def _connect(self) -> None:
        self.add.clicked.connect(self._browse_files); self.remove.clicked.connect(self._remove_selected); self.clear.clicked.connect(self._clear_sources); self.drop.paths_dropped.connect(self._validate_paths); self.browse_dest.clicked.connect(self._browse_destination); self.open_dest.clicked.connect(self._open_destination); self.browse_soffice.clicked.connect(self._browse_backend); self.test_backend.clicked.connect(self._refresh_backend); self.convert.clicked.connect(self._start); self.cancel.clicked.connect(self.request_cancel); self.export_report.clicked.connect(self._export_report); self.destination.textChanged.connect(lambda: self._render()); self.soffice.textEdited.connect(self._backend_path_edited); self.format.currentIndexChanged.connect(self._render); self.table.selectionModel().selectionChanged.connect(lambda: self._render())

    def _remove_selected(self) -> None:
        self._model.remove_rows([item.row() for item in self.table.selectionModel().selectedRows()]); self._render()

    def _clear_sources(self) -> None:
        self._model.clear(); self._last_result = None; self._render()

    def _backend_path_edited(self, _text: str) -> None:
        self._backend_info = None; self.backend.setText("Backend path changed; click Test Backend."); self._render()

    def _browse_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Select PowerPoint Files", "", "PowerPoint (*.pptx)"); self._validate_paths(tuple(Path(p) for p in paths))
    def _validate_paths(self, paths: object) -> None:
        candidates = tuple(Path(p) for p in paths if Path(p).suffix.lower() == ".pptx")
        if candidates: self._start_worker(PresentationValidationWorker(candidates, self._model.source_paths()), "validate")
    def _validation_done(self, values: object) -> None:
        valid = tuple(item[1] for item in values if item[1] is not None); self._model.add_sources(valid)
        for path, source, error in values: self._append_log(f"{'Validated' if source else 'Rejected'} {path.name}: {error or (str(source.slide_count) + ' slides' if source.slide_count else 'valid PPTX')}")
    def _browse_destination(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Destination", self.destination.text());
        if path: self.destination.setText(path)
    def _open_destination(self) -> None:
        path = Path(self.destination.text());
        if path.is_dir(): QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))
    def _browse_backend(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select soffice executable", "", "LibreOffice launcher (soffice.com soffice.exe);;All files (*)");
        if path: self.soffice.setText(path); self._refresh_backend()
    def _refresh_backend(self) -> None:
        configured = Path(self.soffice.text()) if self.soffice.text().strip() else None
        self.backend.setText("Detecting LibreOffice…")
        self._start_worker(PresentationBackendWorker(self._detector, configured), "backend")

    def _backend_done(self, info: object) -> None:
        self._backend_info = info; self.backend.setText(info.message); self.backend.setStyleSheet("color: #8be0b4;" if info.available else "color: #ffb3b3;"); self._render()
    def _start(self) -> None:
        destination = Path(self.destination.text().strip()); selected = self.policy.currentData(); effective = selected
        image_format = self.format.currentData()
        if not isinstance(image_format, ImageOutputFormat):
            image_format = ImageOutputFormat.PNG
        plans = self._planner.plan(self._model.sources(), destination, selected)
        if selected == PdfExportOverwritePolicy.ASK:
            if any(plan.root.exists() for plan in plans):
                answer = QMessageBox.question(self, "Existing presentation output", "Overwrite existing owned outputs? Choose No to skip existing files.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
                if answer == QMessageBox.StandardButton.Cancel: return
                effective = PdfExportOverwritePolicy.OVERWRITE if answer == QMessageBox.StandardButton.Yes else PdfExportOverwritePolicy.SKIP
            else: effective = PdfExportOverwritePolicy.SKIP
        request = PresentationRequest(
            self._model.sources(), destination.resolve(), PresentationOptions(
                dpi=int(self.dpi.currentData()),
                selected_overwrite_policy=selected,
                effective_overwrite_policy=effective,
                keep_generated_pdf=self.keep_pdf.isChecked(),
                create_stitched_image=self.stitch.isChecked(),
                soffice_path=Path(self.soffice.text()) if self.soffice.text().strip() else None,
                compress_images=(
                    image_format is ImageOutputFormat.PNG
                    and self.compress.isChecked()
                ),
                image_format=image_format,
            )
        )
        worker = PresentationExportWorker(self._run, request); worker.progress.connect(self._progressed); worker.completed.connect(self._completed); self._start_worker(worker, "convert")
    def _progressed(self, event: object) -> None:
        if isinstance(event, PresentationProgress): self._model.update_progress(event); self.progress.setValue(event.overall_percent); self.activity.setText(event.activity); self._append_log(event.activity)
    def _completed(self, value: object) -> None:
        if not isinstance(value, PresentationBatchResult): return
        self._last_result = value
        for item in value.results: self._model.apply_result(item); self._append_log(f"{item.source.name}: {item.status.value}")
        self.progress.setValue(100 if not value.cancelled else self.progress.value()); self.activity.setText("Completed" if not value.cancelled else "Cancelled"); self.summary.setText(f"{len(value.results)} presentations; {value.successful_presentations} successful; {value.warning_presentations} warnings; {value.failed_presentations} failed; report: {value.report_path}")
    def _export_report(self) -> None:
        if not self._last_result: return
        path, _ = QFileDialog.getSaveFileName(self, "Export Report", "pptx-export-report.json", "JSON (*.json)")
        if path: self._reporter.export(self._last_result, Path(path))
    def _start_worker(self, worker: object, operation: str) -> None:
        thread = QThread(self); self._thread = thread; self._worker = worker; self._operation = operation; worker.moveToThread(thread); thread.started.connect(worker.run); worker.failed.connect(self._failed); worker.finished.connect(thread.quit); worker.finished.connect(worker.deleteLater); thread.finished.connect(thread.deleteLater); thread.finished.connect(self._cleanup)
        if isinstance(worker, PresentationValidationWorker): worker.completed.connect(self._validation_done)
        if isinstance(worker, PresentationBackendWorker): worker.completed.connect(self._backend_done)
        self.busy_changed.emit(True); self._render(); thread.start()
    def _failed(self, message: str) -> None:
        self._logger.error("Presentation worker failed: %s", message); self._append_log(f"ERROR: {message}"); QMessageBox.critical(self, "Presentation Export Error", message)
    def _cleanup(self) -> None:
        self._thread = self._worker = self._operation = None; self.busy_changed.emit(False); self._render()

    def _append_log(self, message: str) -> None:
        self.log.appendPlainText(f"[{datetime.now().astimezone().strftime('%H:%M:%S')}] {message}")
    def _render(self) -> None:
        busy = self.is_busy; has = self._model.rowCount() > 0; destination = Path(self.destination.text()) if self.destination.text().strip() else None; backend = self._backend_info
        for item in (self.add, self.remove, self.clear, self.drop, self.destination, self.browse_dest, self.dpi, self.policy, self.format, self.keep_pdf, self.stitch, self.soffice, self.browse_soffice, self.test_backend): item.setEnabled(not busy)
        self.compress.setEnabled(not busy and self.format.currentData() is ImageOutputFormat.PNG)
        self.convert.setEnabled(not busy and has and bool(destination and destination.is_dir()) and bool(backend and backend.available)); self.cancel.setEnabled(busy and self._operation == "convert"); self.open_dest.setEnabled(not busy and bool(destination and destination.is_dir())); self.export_report.setEnabled(not busy and self._last_result is not None)
