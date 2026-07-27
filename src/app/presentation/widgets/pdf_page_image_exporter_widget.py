"""Responsive tab for exporting PDF pages as PNG or lossless WebP images."""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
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
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.application.services.pdf_export_file_naming import OutputPathPlanner
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.export_pdf_pages import ExportPdfPagesUseCase
from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.domain.enums import MessageLevel, PdfExportOverwritePolicy
from app.domain.pdf_export_models import (
    BatchConversionResult,
    ImageOutputFormat,
    PdfConversionRequest,
    PdfExportProgress,
    PngCompressionOptions,
    StitchingOptions,
    PdfValidationResult,
)
from app.domain.ports import PdfConversionReportExporter
from app.presentation.models.pdf_export_table_model import PdfExportTableModel
from app.presentation.widgets.pdf_drop_area import PdfDropArea
from app.presentation.workers.pdf_export_worker import PdfExportWorker, PdfValidationWorker


class PdfPageImageExporterWidget(QWidget):
    """Self-contained workflow tab with background validation and conversion."""

    busy_changed = pyqtSignal(bool)

    def __init__(
        self,
        validate_use_case: ValidatePdfExportFilesUseCase,
        export_use_case: ExportPdfPagesUseCase,
        cancel_active_operation: CancelActiveOperationUseCase,
        output_planner: OutputPathPlanner,
        report_exporter: PdfConversionReportExporter,
        logger: logging.Logger | None = None,
    ) -> None:
        super().__init__()
        self._validate_use_case = validate_use_case
        self._export_use_case = export_use_case
        self._cancel_active_operation = cancel_active_operation
        self._output_planner = output_planner
        self._report_exporter = report_exporter
        self._logger = logger or logging.getLogger(__name__)
        self._table_model = PdfExportTableModel()
        self._worker_thread: QThread | None = None
        self._worker: object | None = None
        self._operation_kind: str | None = None
        self._destination_writable = False
        self._last_result: BatchConversionResult | None = None
        self._last_progress_pdf: Path | None = None
        self._build_ui()
        self._connect_signals()
        self._render_state()

    @property
    def is_busy(self) -> bool:
        return self._worker_thread is not None

    def request_cancel(self) -> bool:
        if self._operation_kind != "export":
            return False
        cancelled = self._cancel_active_operation.execute()
        if cancelled:
            self.cancel_button.setEnabled(False)
            self.activity_label.setText("Cancellation requested; finishing the current page safely…")
            self._append_log(MessageLevel.WARNING, None, None, "Cancellation requested.")
        return cancelled

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(self._build_file_card())
        layout.addWidget(self._build_output_card())
        layout.addWidget(self._build_conversion_card())
        layout.addWidget(self._build_log_card(), stretch=1)

    def _build_file_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel("PDF Page Image Exporter")
        title.setObjectName("sectionLabel")
        privacy = QLabel("Your PDF files are processed locally and are not uploaded.")
        privacy.setWordWrap(True)
        privacy.setStyleSheet("color: #8be0b4;")

        actions = QHBoxLayout()
        self.add_button = QPushButton("Add PDFs")
        self.remove_button = QPushButton("Remove Selected")
        self.clear_button = QPushButton("Clear All")
        actions.addWidget(self.add_button)
        actions.addWidget(self.remove_button)
        actions.addWidget(self.clear_button)
        actions.addStretch(1)

        self.drop_area = PdfDropArea()
        self.file_table = QTableView()
        self.file_table.setModel(self._table_model)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setMinimumHeight(220)
        header = self.file_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(title)
        layout.addWidget(privacy)
        layout.addLayout(actions)
        layout.addWidget(self.drop_area)
        layout.addWidget(self.file_table)
        return card

    def _build_output_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(18, 18, 18, 18)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        destination_label = QLabel("Destination folder")
        destination_label.setObjectName("sectionLabel")
        self.destination_edit = QLineEdit()
        self.destination_edit.setPlaceholderText(r"Example: C:\Documents\PDF Images")
        self.browse_button = QPushButton("Browse")
        self.open_destination_button = QPushButton("Open Destination")
        self.destination_status = QLabel("Select a writable destination folder.")

        dpi_label = QLabel("DPI")
        dpi_label.setObjectName("sectionLabel")
        self.dpi_combo = QComboBox()
        for dpi in (150, 200, 300):
            self.dpi_combo.addItem(f"{dpi} DPI", dpi)
        self.dpi_combo.setCurrentIndex(1)

        overwrite_label = QLabel("Overwrite policy")
        overwrite_label.setObjectName("sectionLabel")
        self.overwrite_combo = QComboBox()
        for policy in PdfExportOverwritePolicy:
            self.overwrite_combo.addItem(policy.value, policy)

        format_label = QLabel("Image format")
        format_label.setObjectName("sectionLabel")
        self.format_combo = QComboBox()
        for image_format in ImageOutputFormat:
            self.format_combo.addItem(image_format.value, image_format)

        self.stitch_checkbox = QCheckBox("Create stitched image per PDF")
        self.stitch_checkbox.setChecked(False)
        self.compress_checkbox = QCheckBox(
            "Use maximum lossless PNG compression (smaller files, slower)"
        )
        self.compress_checkbox.setChecked(False)
        self.compress_checkbox.setToolTip(
            "Keeps PNG dimensions and visual quality unchanged; encoding takes longer."
        )
        self.stitch_spacing_spin = QSpinBox()
        self.stitch_spacing_spin.setRange(0, 1000)
        self.stitch_spacing_spin.setValue(20)
        self.stitch_spacing_spin.setSuffix(" px spacing")
        self.stitch_spacing_spin.setEnabled(False)
        self.stitch_format_label = QLabel("Stitched format")
        self.stitch_format_label.setObjectName("sectionLabel")
        self.stitch_format_combo = QComboBox()
        self.stitch_format_combo.addItem("Same as page images", None)
        for image_format in ImageOutputFormat:
            self.stitch_format_combo.addItem(image_format.value, image_format)
        self.stitch_format_combo.setToolTip(
            "Choose WebP Lossless for only the stitched image while keeping page images PNG."
        )

        grid.addWidget(destination_label, 0, 0)
        grid.addWidget(self.destination_edit, 1, 0, 1, 3)
        grid.addWidget(self.browse_button, 1, 3)
        grid.addWidget(self.open_destination_button, 1, 4)
        grid.addWidget(self.destination_status, 2, 0, 1, 5)
        grid.addWidget(dpi_label, 3, 0)
        grid.addWidget(self.dpi_combo, 4, 0)
        grid.addWidget(overwrite_label, 3, 1)
        grid.addWidget(self.overwrite_combo, 4, 1, 1, 3)
        grid.addWidget(format_label, 3, 4)
        grid.addWidget(self.format_combo, 4, 4)
        grid.addWidget(self.compress_checkbox, 5, 0, 1, 4)
        grid.addWidget(self.stitch_checkbox, 6, 0, 1, 2)
        grid.addWidget(self.stitch_spacing_spin, 6, 2)
        grid.addWidget(self.stitch_format_label, 6, 3)
        grid.addWidget(self.stitch_format_combo, 6, 4)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 2)
        return card

    def _build_conversion_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(9)

        actions = QHBoxLayout()
        self.convert_button = QPushButton("Convert")
        self.convert_button.setProperty("variant", "primary")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setProperty("variant", "danger")
        self.export_report_button = QPushButton("Export JSON Report")
        actions.addWidget(self.convert_button)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.export_report_button)
        actions.addStretch(1)

        self.overall_progress = QProgressBar()
        self.overall_progress.setRange(0, 100)
        self.activity_label = QLabel("Ready.")
        self.activity_label.setWordWrap(True)
        self.summary_label = QLabel("No conversion has run yet.")
        self.summary_label.setWordWrap(True)

        layout.addLayout(actions)
        layout.addWidget(self.overall_progress)
        layout.addWidget(self.activity_label)
        layout.addWidget(self.summary_label)
        return card

    def _build_log_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        title = QLabel("Messages")
        title.setObjectName("sectionLabel")
        self.log_table = QTableWidget(0, 5)
        self.log_table.setHorizontalHeaderLabels(
            ("Timestamp", "Severity", "PDF filename", "Page", "Message")
        )
        self.log_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.log_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.log_table.setAlternatingRowColors(True)
        self.log_table.verticalHeader().setVisible(False)
        self.log_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.log_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.log_table.setMinimumHeight(160)
        layout.addWidget(title)
        layout.addWidget(self.log_table)
        return card

    def _connect_signals(self) -> None:
        self.add_button.clicked.connect(self._browse_pdfs)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self._clear_files)
        self.drop_area.paths_dropped.connect(self._validate_paths)
        self.destination_edit.textChanged.connect(self._on_destination_text_changed)
        self.destination_edit.editingFinished.connect(self._validate_destination)
        self.browse_button.clicked.connect(self._browse_destination)
        self.open_destination_button.clicked.connect(self._open_destination)
        self.convert_button.clicked.connect(self._start_export)
        self.cancel_button.clicked.connect(self.request_cancel)
        self.export_report_button.clicked.connect(self._export_report)
        self.stitch_checkbox.toggled.connect(self._render_state)
        self.format_combo.currentIndexChanged.connect(self._render_state)
        self.file_table.selectionModel().selectionChanged.connect(self._render_state)

    def _browse_pdfs(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select PDF Files",
            "",
            "PDF files (*.pdf)",
        )
        if paths:
            self._validate_paths(tuple(Path(path) for path in paths))

    def _validate_paths(self, paths: object) -> None:
        if self.is_busy:
            return
        candidates = tuple(Path(path) for path in paths)  # type: ignore[arg-type]
        if not candidates:
            return
        self._append_log(MessageLevel.INFO, None, None, f"Validating {len(candidates)} selected file(s)…")
        worker = PdfValidationWorker(
            self._validate_use_case,
            candidates,
            self._table_model.source_paths(),
        )
        worker.completed.connect(self._on_validation_completed)
        self._start_worker(worker, "validation")

    def _on_validation_completed(self, value: object) -> None:
        results = tuple(value)
        valid = tuple(
            result.info
            for result in results
            if isinstance(result, PdfValidationResult) and result.is_valid and result.info is not None
        )
        self._table_model.add_documents(valid)
        for result in results:
            if not isinstance(result, PdfValidationResult):
                continue
            level = MessageLevel.SUCCESS if result.is_valid else MessageLevel.WARNING
            page_text = f" ({result.info.page_count} pages)" if result.info else ""
            self._append_log(level, result.path, None, f"{result.message}{page_text}")

    def _remove_selected(self) -> None:
        rows = [index.row() for index in self.file_table.selectionModel().selectedRows()]
        self._table_model.remove_rows(rows)
        self._last_result = None
        self._render_state()

    def _clear_files(self) -> None:
        self._table_model.clear()
        self._last_result = None
        self._render_state()

    def _browse_destination(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            "Select or Create Destination Folder",
            self.destination_edit.text().strip(),
            QFileDialog.Option.ShowDirsOnly,
        )
        if directory:
            self.destination_edit.setText(directory)
            self._validate_destination()

    def _on_destination_text_changed(self) -> None:
        self._destination_writable = False
        self.destination_status.setText("Press Enter or leave the field to validate this folder.")
        self._render_state()

    def _validate_destination(self) -> None:
        path = Path(self.destination_edit.text().strip()) if self.destination_edit.text().strip() else None
        self._destination_writable = bool(path and path.exists() and path.is_dir() and _write_probe(path))
        self.destination_status.setText(
            "Destination is writable."
            if self._destination_writable
            else "Destination must be an existing writable folder."
        )
        self._render_state()

    def _open_destination(self) -> None:
        path = Path(self.destination_edit.text().strip())
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                QMessageBox.information(self, "Destination", str(path))
        except OSError as exc:
            self._show_error("Could Not Open Destination", str(exc))

    def _start_export(self) -> None:
        if self.is_busy:
            return
        self._validate_destination()
        if not self._destination_writable:
            return
        sources = self._table_model.source_infos()
        if not sources:
            return

        selected_policy = self.overwrite_combo.currentData()
        if not isinstance(selected_policy, PdfExportOverwritePolicy):
            selected_policy = PdfExportOverwritePolicy.ASK
        effective_policy = selected_policy
        image_format = self.format_combo.currentData()
        if not isinstance(image_format, ImageOutputFormat):
            image_format = ImageOutputFormat.PNG
        stitched_format = self.stitch_format_combo.currentData()
        if stitched_format is not None and not isinstance(
            stitched_format, ImageOutputFormat
        ):
            stitched_format = None
        resolved_stitched_format = stitched_format or image_format
        if selected_policy == PdfExportOverwritePolicy.ASK:
            plans = self._output_planner.plan(
                sources,
                Path(self.destination_edit.text().strip()),
                selected_policy,
                image_format,
            )
            existing = list(self._output_planner.existing_page_outputs(plans))
            if self.stitch_checkbox.isChecked():
                existing.extend(
                    self._output_planner.existing_stitched_outputs(
                        plans, resolved_stitched_format
                    )
                )
            if existing:
                answer = QMessageBox.question(
                    self,
                    "Existing Export Images",
                    f"{len(existing)} expected output file(s) already exist.\n\n"
                    "Choose Yes to overwrite all, No to skip all, or Cancel to stop.",
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No
                    | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer == QMessageBox.StandardButton.Cancel:
                    return
                effective_policy = (
                    PdfExportOverwritePolicy.OVERWRITE
                    if answer == QMessageBox.StandardButton.Yes
                    else PdfExportOverwritePolicy.SKIP
                )
            else:
                # A file created after preflight must not be overwritten silently.
                effective_policy = PdfExportOverwritePolicy.SKIP

        request = PdfConversionRequest(
            sources=sources,
            destination=Path(self.destination_edit.text().strip()).resolve(),
            dpi=int(self.dpi_combo.currentData()),
            selected_overwrite_policy=selected_policy,
            effective_overwrite_policy=effective_policy,
            stitching=StitchingOptions(
                enabled=self.stitch_checkbox.isChecked(),
                page_spacing_px=self.stitch_spacing_spin.value(),
                stitched_image_format=stitched_format,
            ),
            compression=PngCompressionOptions(
                enabled=(
                    image_format is ImageOutputFormat.PNG
                    and self.compress_checkbox.isChecked()
                )
            ),
            image_format=image_format,
        )
        self._last_result = None
        self._last_progress_pdf = None
        self._table_model.reset_progress()
        self.overall_progress.setValue(0)
        self.summary_label.setText("Conversion is running.")
        self._append_log(
            MessageLevel.INFO,
            None,
            None,
            f"Starting {request.image_format.value} export at {request.dpi} DPI "
            f"with {selected_policy.value}; "
            f"maximum lossless PNG compression "
            f"{'enabled' if request.compression.enabled else 'disabled'}; "
            f"stitched format {resolved_stitched_format.value}.",
        )
        worker = PdfExportWorker(self._export_use_case, request)
        worker.progress.connect(self._on_progress)
        worker.completed.connect(self._on_export_completed)
        self._start_worker(worker, "export")

    def _on_progress(self, value: object) -> None:
        if not isinstance(value, PdfExportProgress):
            return
        self._table_model.update_progress(value)
        self.overall_progress.setValue(value.overall_percent)
        self.activity_label.setText(
            f"{value.activity} | PDF {value.current_pdf_index}/{value.total_pdfs} | "
            f"Completed PDFs {value.completed_pdfs}/{value.total_pdfs} | "
            f"Success {value.successful_pages}, skipped {value.skipped_pages}, "
            f"failed {value.failed_pages} | {value.elapsed_seconds:.1f}s"
        )
        if value.current_pdf is not None and value.current_pdf != self._last_progress_pdf:
            self._last_progress_pdf = value.current_pdf
            self._append_log(
                MessageLevel.INFO,
                value.current_pdf,
                None,
                f"Started conversion ({value.current_pdf_pages} pages).",
            )

    def _on_export_completed(self, value: object) -> None:
        if not isinstance(value, BatchConversionResult):
            self._on_worker_failed("Conversion returned an unexpected result.")
            return
        self._last_result = value
        for pdf_result in value.pdf_results:
            self._table_model.apply_result(pdf_result)
            level = MessageLevel.SUCCESS if pdf_result.is_fully_successful else MessageLevel.WARNING
            self._append_log(
                level,
                pdf_result.source_pdf,
                None,
                f"{pdf_result.status.value}: {pdf_result.successful_pages} successful, "
                f"{pdf_result.skipped_pages} skipped, {pdf_result.failed_pages} failed, "
                f"{pdf_result.cancelled_pages} cancelled.",
            )
            for page in pdf_result.page_results:
                if page.status.value in {"Failed", "Skipped", "Cancelled"}:
                    self._append_log(
                        MessageLevel.ERROR if page.status.value == "Failed" else MessageLevel.WARNING,
                        page.pdf_path,
                        page.page_number,
                        page.error_message or page.status.value,
                    )
            stitching = pdf_result.stitching
            if stitching.enabled:
                level = (
                    MessageLevel.SUCCESS
                    if stitching.status.value == "Success" and not stitching.warnings
                    else MessageLevel.WARNING
                )
                detail = (
                    f"Stitching {stitching.status.value}"
                    + (
                        f": {stitching.output_path.name}"
                        if stitching.output_path else ""
                    )
                    + (
                        f" — {stitching.error_message}"
                        if stitching.error_message else ""
                    )
                )
                self._append_log(level, pdf_result.source_pdf, None, detail)
                for warning in stitching.warnings:
                    self._append_log(
                        MessageLevel.WARNING,
                        pdf_result.source_pdf,
                        None,
                        f"Stitching warning: {warning}",
                    )
        self.overall_progress.setValue(
            100 if value.cancelled_pages == 0 else value.successful_pages * 100 // max(1, value.total_declared_pages)
        )
        self.activity_label.setText(value.status.value)
        self.summary_label.setText(
            f"{value.status.value}: {value.total_pdfs} PDF(s), {value.total_declared_pages} pages; "
            f"{value.successful_pages} successful, {value.skipped_pages} skipped, "
            f"{value.failed_pages} failed, {value.cancelled_pages} cancelled; "
            f"stitched {sum(pdf.stitching.status.value == 'Success' for pdf in value.pdf_results)}, "
            f"stitch warnings/failures "
            f"{sum(pdf.stitching.enabled and (pdf.stitching.status.value != 'Success' or bool(pdf.stitching.warnings)) for pdf in value.pdf_results)}; "
            f"elapsed {value.elapsed_seconds:.1f}s."
        )

    def _export_report(self) -> None:
        if self._last_result is None:
            return
        default_name = f"pdf-export-report-{self._last_result.job_id}.json"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Conversion Report",
            str(self._last_result.request.destination / default_name),
            "JSON files (*.json)",
        )
        if not path:
            return
        try:
            exported = self._report_exporter.export_json(self._last_result, Path(path))
        except Exception as exc:
            self._logger.exception("Could not export PDF conversion report")
            self._show_error("Report Export Failed", str(exc))
            return
        self._append_log(MessageLevel.SUCCESS, None, None, f"Report exported to {exported}")

    def _start_worker(self, worker: object, operation_kind: str) -> None:
        thread = QThread(self)
        self._worker = worker
        self._worker_thread = thread
        self._operation_kind = operation_kind
        worker.moveToThread(thread)  # type: ignore[attr-defined]
        thread.started.connect(worker.run)  # type: ignore[attr-defined]
        worker.failed.connect(self._on_worker_failed)  # type: ignore[attr-defined]
        worker.finished.connect(thread.quit)  # type: ignore[attr-defined]
        worker.finished.connect(worker.deleteLater)  # type: ignore[attr-defined]
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._cleanup_worker)
        self.busy_changed.emit(True)
        self._render_state()
        thread.start()

    def _on_worker_failed(self, message: str) -> None:
        self._logger.error("PDF exporter worker failed: %s", message)
        self._append_log(MessageLevel.ERROR, None, None, message)
        self.activity_label.setText(f"Failed: {message}")
        self._show_error("PDF Exporter Error", message)

    def _cleanup_worker(self) -> None:
        self._worker = None
        self._worker_thread = None
        self._operation_kind = None
        self.busy_changed.emit(False)
        self._render_state()

    def _render_state(self) -> None:
        busy = self.is_busy
        has_files = bool(self._table_model.rowCount())
        has_selection = bool(self.file_table.selectionModel().selectedRows())
        self.add_button.setEnabled(not busy)
        self.drop_area.setEnabled(not busy)
        self.remove_button.setEnabled(not busy and has_selection)
        self.clear_button.setEnabled(not busy and has_files)
        self.destination_edit.setEnabled(not busy)
        self.browse_button.setEnabled(not busy)
        self.dpi_combo.setEnabled(not busy)
        self.overwrite_combo.setEnabled(not busy)
        self.format_combo.setEnabled(not busy)
        self.compress_checkbox.setEnabled(
            not busy and self.format_combo.currentData() is ImageOutputFormat.PNG
        )
        self.stitch_checkbox.setEnabled(not busy)
        self.stitch_spacing_spin.setEnabled(
            not busy and self.stitch_checkbox.isChecked()
        )
        self.stitch_format_label.setEnabled(
            not busy and self.stitch_checkbox.isChecked()
        )
        self.stitch_format_combo.setEnabled(
            not busy and self.stitch_checkbox.isChecked()
        )
        self.convert_button.setEnabled(not busy and has_files and self._destination_writable)
        self.cancel_button.setEnabled(busy and self._operation_kind == "export")
        destination = Path(self.destination_edit.text().strip()) if self.destination_edit.text().strip() else None
        self.open_destination_button.setEnabled(bool(destination and destination.is_dir()) and not busy)
        self.export_report_button.setEnabled(self._last_result is not None and not busy)

    def _append_log(
        self,
        level: MessageLevel,
        pdf_path: Path | None,
        page_number: int | None,
        message: str,
    ) -> None:
        if self.log_table.rowCount() >= 2000:
            self.log_table.removeRow(0)
        row = self.log_table.rowCount()
        self.log_table.insertRow(row)
        values = (
            datetime.now().strftime("%H:%M:%S"),
            level.value.upper(),
            pdf_path.name if pdf_path else "",
            str(page_number) if page_number is not None else "",
            message,
        )
        for column, value in enumerate(values):
            self.log_table.setItem(row, column, QTableWidgetItem(value))
        self.log_table.scrollToBottom()

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)


def _write_probe(directory: Path) -> bool:
    try:
        descriptor, name = tempfile.mkstemp(prefix=".pdf-export-write-test-", dir=directory)
        os.close(descriptor)
        Path(name).unlink()
        return True
    except OSError:
        return False
