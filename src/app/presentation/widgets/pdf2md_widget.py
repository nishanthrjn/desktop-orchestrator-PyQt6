"""PDF-to-Markdown Converter and Markdown Merge tab widget."""

from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.application.services.pdf2md_config import (
    MergeConfig,
    Pdf2MdConfig,
    Pdf2MdConfigError,
    SortConfig,
    load_config,
)
from app.application.use_cases.convert_pdfs import ConvertPdfsUseCase
from app.application.use_cases.merge_markdowns import MergeMarkdownsUseCase
from app.domain.enums import MessageLevel
from app.domain.pdf2md_models import (
    ConversionSummary,
    MergeResult,
    Pdf2MdProgressEvent,
)
from app.presentation.workers.pdf2md_worker import ConvertPdfsWorker, MergeMarkdownsWorker


class Pdf2MdWidget(QWidget):
    """Tab widget for converting PDFs to Markdown and merging Markdown files."""

    busy_changed = pyqtSignal(bool)

    def __init__(
        self,
        convert_use_case: ConvertPdfsUseCase,
        merge_use_case: MergeMarkdownsUseCase,
        logger: logging.Logger | None = None,
    ) -> None:
        super().__init__()
        self._convert_use_case = convert_use_case
        self._merge_use_case = merge_use_case
        self._logger = logger or logging.getLogger(__name__)
        self._worker_thread: QThread | None = None
        self._worker: object | None = None
        self._build_ui()
        self._connect_signals()
        self._render_idle()

    # ------------------------------------------------------------------ build

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        layout.addWidget(self._build_convert_card())
        layout.addWidget(self._build_merge_card())
        layout.addWidget(self._build_actions_card())
        layout.addWidget(self._build_progress_card())
        layout.addWidget(self._build_log_card(), stretch=1)

    def _build_convert_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(20, 20, 20, 20)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        hdr = QLabel("PDF to Markdown Conversion")
        hdr.setObjectName("sectionLabel")
        grid.addWidget(hdr, 0, 0, 1, 3)

        input_label = QLabel("&Input (file or folder)")
        input_label.setObjectName("sectionLabel")
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText(r"Example: C:\Documents\PDFs")
        self.input_browse_btn = QPushButton("Browse Folder")
        self.input_browse_file_btn = QPushButton("Browse File")
        input_label.setBuddy(self.input_edit)

        output_label = QLabel("&Output Directory")
        output_label.setObjectName("sectionLabel")
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText(r"Example: C:\Documents\Markdown")
        self.output_browse_btn = QPushButton("Browse")
        output_label.setBuddy(self.output_edit)

        config_label = QLabel("Config YAML (optional)")
        config_label.setObjectName("sectionLabel")
        self.config_edit = QLineEdit()
        self.config_edit.setPlaceholderText("Leave blank to use defaults")
        self.config_browse_btn = QPushButton("Browse")

        engine_label = QLabel("Engine")
        engine_label.setObjectName("sectionLabel")
        self.engine_combo = QComboBox()
        self.engine_combo.addItem("PyMuPDF (default)", "pymupdf")
        self.engine_combo.addItem("Marker", "marker")

        self.recursive_checkbox = QCheckBox("Recursive (include sub-folders)")
        self.recursive_checkbox.setChecked(True)

        merge_label = QLabel("Merge Settings")
        merge_label.setObjectName("sectionLabel")
        self.merge_after_checkbox = QCheckBox("Merge after conversion")
        self.merge_filename_edit = QLineEdit()
        self.merge_filename_edit.setPlaceholderText("combined.md")
        self.merge_filename_edit.setText("combined.md")

        self.toc_checkbox = QCheckBox("Generate Table of Contents")
        self.toc_checkbox.setChecked(True)
        toc_depth_label = QLabel("ToC Depth")
        toc_depth_label.setObjectName("sectionLabel")
        self.toc_depth_spin = QSpinBox()
        self.toc_depth_spin.setRange(1, 6)
        self.toc_depth_spin.setValue(3)

        asset_handling_label = QLabel("Asset Handling")
        asset_handling_label.setObjectName("sectionLabel")
        self.asset_handling_combo = QComboBox()
        self.asset_handling_combo.addItem("Copy", "copy")
        self.asset_handling_combo.addItem("Move", "move")
        self.asset_handling_combo.addItem("Symlink", "symlink")

        row = 1
        grid.addWidget(input_label, row, 0); row += 1
        grid.addWidget(self.input_edit, row, 0, 1, 2)
        grid.addWidget(self.input_browse_btn, row, 2)
        grid.addWidget(self.input_browse_file_btn, row, 3); row += 1

        grid.addWidget(output_label, row, 0); row += 1
        grid.addWidget(self.output_edit, row, 0, 1, 2)
        grid.addWidget(self.output_browse_btn, row, 2); row += 1

        grid.addWidget(config_label, row, 0); row += 1
        grid.addWidget(self.config_edit, row, 0, 1, 2)
        grid.addWidget(self.config_browse_btn, row, 2); row += 1

        grid.addWidget(engine_label, row, 0)
        grid.addWidget(self.engine_combo, row, 1)
        grid.addWidget(self.recursive_checkbox, row, 2); row += 1

        grid.addWidget(merge_label, row, 0); row += 1
        grid.addWidget(self.merge_after_checkbox, row, 0)
        grid.addWidget(self.merge_filename_edit, row, 1)
        grid.addWidget(self.toc_checkbox, row, 2); row += 1

        grid.addWidget(toc_depth_label, row, 0)
        grid.addWidget(self.toc_depth_spin, row, 1)
        grid.addWidget(asset_handling_label, row, 2)
        grid.addWidget(self.asset_handling_combo, row, 3); row += 1

        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 1)
        grid.setColumnStretch(3, 1)
        return card

    def _build_merge_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(20, 20, 20, 20)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        hdr = QLabel("Merge Existing Markdown Files")
        hdr.setObjectName("sectionLabel")
        grid.addWidget(hdr, 0, 0, 1, 3)

        md_input_label = QLabel("&Markdown Input Directory")
        md_input_label.setObjectName("sectionLabel")
        self.md_input_edit = QLineEdit()
        self.md_input_edit.setPlaceholderText(r"Example: C:\Documents\Markdown")
        self.md_input_browse_btn = QPushButton("Browse")
        md_input_label.setBuddy(self.md_input_edit)

        md_output_label = QLabel("&Output .md File")
        md_output_label.setObjectName("sectionLabel")
        self.md_output_edit = QLineEdit()
        self.md_output_edit.setPlaceholderText(r"Example: C:\Documents\combined.md")
        self.md_output_browse_btn = QPushButton("Browse")
        md_output_label.setBuddy(self.md_output_edit)

        self.discovered_label = QLabel("Discovered files will appear here after browsing.")
        self.discovered_label.setObjectName("metaLabel")
        self.discovered_label.setWordWrap(True)

        grid.addWidget(md_input_label, 1, 0);
        grid.addWidget(self.md_input_edit, 2, 0, 1, 2)
        grid.addWidget(self.md_input_browse_btn, 2, 2)
        grid.addWidget(md_output_label, 3, 0)
        grid.addWidget(self.md_output_edit, 4, 0, 1, 2)
        grid.addWidget(self.md_output_browse_btn, 4, 2)
        grid.addWidget(self.discovered_label, 5, 0, 1, 3)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 1)
        return card

    def _build_actions_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(12)

        self.convert_btn = QPushButton("Start Conversion")
        self.convert_btn.setProperty("variant", "primary")
        self.merge_btn = QPushButton("Merge Markdown Files")
        self.merge_btn.setProperty("variant", "primary")

        layout.addWidget(self.convert_btn)
        layout.addWidget(self.merge_btn)
        layout.addStretch(1)
        return card

    def _build_progress_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        hdr = QLabel("Progress")
        hdr.setObjectName("sectionLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_label = QLabel("Ready.")
        self.progress_label.setWordWrap(True)

        layout.addWidget(hdr)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.progress_label)
        return card

    def _build_log_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(8)

        hdr = QLabel("Operation Log")
        hdr.setObjectName("sectionLabel")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setUndoRedoEnabled(False)
        self.log_view.document().setMaximumBlockCount(2000)
        self.log_view.setMinimumHeight(150)
        self.log_view.setPlaceholderText("Operation output will appear here.")

        layout.addWidget(hdr)
        layout.addWidget(self.log_view)
        return card

    # --------------------------------------------------------------- signals

    def _connect_signals(self) -> None:
        self.input_browse_btn.clicked.connect(self._browse_input_folder)
        self.input_browse_file_btn.clicked.connect(self._browse_input_file)
        self.output_browse_btn.clicked.connect(self._browse_output_dir)
        self.config_browse_btn.clicked.connect(self._browse_config)
        self.md_input_browse_btn.clicked.connect(self._browse_md_input)
        self.md_input_edit.textChanged.connect(self._refresh_discovered)
        self.md_output_browse_btn.clicked.connect(self._browse_md_output)
        self.convert_btn.clicked.connect(self._start_conversion)
        self.merge_btn.clicked.connect(self._start_merge)

    # ------------------------------------------------------------- browsing

    def _browse_input_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Input Folder", self.input_edit.text() or "")
        if d:
            self.input_edit.setText(d)

    def _browse_input_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select PDF File", self.input_edit.text() or "", "PDF files (*.pdf)")
        if path:
            self.input_edit.setText(path)

    def _browse_output_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Output Directory", self.output_edit.text() or "")
        if d:
            self.output_edit.setText(d)

    def _browse_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Config YAML", self.config_edit.text() or "", "YAML files (*.yaml *.yml)"
        )
        if path:
            self.config_edit.setText(path)

    def _browse_md_input(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Markdown Input Directory", self.md_input_edit.text() or "")
        if d:
            self.md_input_edit.setText(d)

    def _browse_md_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Select Output Markdown File", self.md_output_edit.text() or "", "Markdown files (*.md)"
        )
        if path:
            self.md_output_edit.setText(path)

    def _refresh_discovered(self) -> None:
        from app.infrastructure.pdf2md.discovery import discover_markdowns

        text = self.md_input_edit.text().strip()
        if not text:
            self.discovered_label.setText("Discovered files will appear here after browsing.")
            return
        input_dir = Path(text)
        if not input_dir.is_dir():
            self.discovered_label.setText("Directory does not exist.")
            return
        files = discover_markdowns(input_dir)
        if not files:
            self.discovered_label.setText("No .md files found in this directory.")
        else:
            names = ", ".join(p.name for p in files[:6])
            extra = f" (+{len(files) - 6} more)" if len(files) > 6 else ""
            self.discovered_label.setText(f"{len(files)} file(s): {names}{extra}")

    # ------------------------------------------------------------ operations

    def _build_config(self) -> Pdf2MdConfig:
        config_path_text = self.config_edit.text().strip()
        if config_path_text:
            return load_config(Path(config_path_text))

        engine = self.engine_combo.currentData() or "pymupdf"
        sort_config = SortConfig()
        merge_config = MergeConfig(
            enable=self.merge_after_checkbox.isChecked(),
            output_filename=self.merge_filename_edit.text().strip() or "combined.md",
            toc=self.toc_checkbox.isChecked(),
            toc_depth=self.toc_depth_spin.value(),
            asset_handling=self.asset_handling_combo.currentData() or "copy",
            sort=sort_config,
        )
        from app.application.services.pdf2md_config import (
            MarkerConfig, OcrConfig, OutputConfig, PreprocessingConfig, TablesConfig
        )
        return Pdf2MdConfig(
            engine=engine,
            marker=MarkerConfig(),
            tables=TablesConfig(),
            ocr=OcrConfig(),
            output=OutputConfig(),
            preprocessing=PreprocessingConfig(),
            merge=merge_config,
        )

    def _start_conversion(self) -> None:
        if self._worker_thread is not None:
            return

        try:
            config = self._build_config()
        except (Pdf2MdConfigError, ValueError) as exc:
            self._show_error("Configuration Error", str(exc))
            return

        self._log_view_clear()
        self._set_busy(True)
        self._write_log("Starting PDF conversion...")

        worker = ConvertPdfsWorker(
            use_case=self._convert_use_case,
            input_text=self.input_edit.text(),
            output_dir_text=self.output_edit.text(),
            config=config,
            recursive=self.recursive_checkbox.isChecked(),
            do_merge=self.merge_after_checkbox.isChecked(),
        )
        self._start_worker(worker)

    def _start_merge(self) -> None:
        if self._worker_thread is not None:
            return

        try:
            config = self._build_config()
        except (Pdf2MdConfigError, ValueError) as exc:
            self._show_error("Configuration Error", str(exc))
            return

        merge_config = config.merge

        self._log_view_clear()
        self._set_busy(True)
        self._write_log("Starting Markdown merge...")

        worker = MergeMarkdownsWorker(
            use_case=self._merge_use_case,
            input_dir_text=self.md_input_edit.text(),
            output_file_text=self.md_output_edit.text(),
            config=merge_config,
        )
        self._start_worker(worker)

    def _start_worker(self, worker: object) -> None:
        thread = QThread(self)
        self._worker = worker
        self._worker_thread = thread
        worker.moveToThread(thread)  # type: ignore[attr-defined]
        thread.started.connect(worker.run)  # type: ignore[attr-defined]
        worker.progress.connect(self._on_progress)  # type: ignore[attr-defined]
        worker.completed.connect(self._on_completed)  # type: ignore[attr-defined]
        worker.failed.connect(self._on_failed)  # type: ignore[attr-defined]
        worker.finished.connect(thread.quit)  # type: ignore[attr-defined]
        worker.finished.connect(worker.deleteLater)  # type: ignore[attr-defined]
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._cleanup_worker)
        thread.start()

    def _on_progress(self, event: Pdf2MdProgressEvent) -> None:
        self._write_log(event.message, event.level)
        if event.percent is not None:
            self.progress_bar.setValue(event.percent)
            self.progress_label.setText(event.message)

    def _on_completed(self, result: object) -> None:
        if isinstance(result, ConversionSummary):
            summary = (
                f"Conversion complete: {result.converted}/{result.total_pdfs} PDFs, "
                f"{result.total_images} image(s)"
            )
            if result.merge_result is not None:
                summary += f" | Merged → {result.merge_result.output_file.name}"
            self._write_log(summary)
            self.progress_label.setText(summary)
            self.progress_bar.setValue(100)
        elif isinstance(result, MergeResult):
            summary = (
                f"Merge complete: {result.input_count} files → {result.output_file.name} "
                f"({result.copied_assets} assets)"
            )
            if result.missing_assets:
                summary += f" | {result.missing_assets} missing asset(s)"
            self._write_log(summary)
            self.progress_label.setText(summary)
            self.progress_bar.setValue(100)

    def _on_failed(self, message: str) -> None:
        self._write_log(f"Error: {message}", MessageLevel.ERROR)
        self.progress_label.setText(f"Failed: {message}")
        self._show_error("Operation Failed", message)

    def _cleanup_worker(self) -> None:
        self._worker = None
        self._worker_thread = None
        self._set_busy(False)

    # -------------------------------------------------------------- helpers

    def _render_idle(self) -> None:
        self.progress_bar.setValue(0)
        self.progress_label.setText("Ready.")

    def _set_busy(self, is_busy: bool) -> None:
        self.busy_changed.emit(is_busy)
        for widget in (
            self.input_edit, self.input_browse_btn, self.input_browse_file_btn,
            self.output_edit, self.output_browse_btn,
            self.config_edit, self.config_browse_btn,
            self.engine_combo, self.recursive_checkbox,
            self.merge_after_checkbox, self.merge_filename_edit,
            self.toc_checkbox, self.toc_depth_spin, self.asset_handling_combo,
            self.md_input_edit, self.md_input_browse_btn,
            self.md_output_edit, self.md_output_browse_btn,
            self.convert_btn, self.merge_btn,
        ):
            widget.setEnabled(not is_busy)  # type: ignore[union-attr]
        if is_busy:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)

    def _log_view_clear(self) -> None:
        self.log_view.clear()

    def _write_log(self, message: str, level: MessageLevel = MessageLevel.INFO) -> None:
        prefix = level.value.upper()
        self.log_view.appendPlainText(f"[{prefix}] {message}")
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _show_error(self, title: str, message: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(message)
        box.exec()
