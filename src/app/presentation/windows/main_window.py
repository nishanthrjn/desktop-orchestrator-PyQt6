"""Main desktop window for the Robocopy Orchestrator MVP."""

from __future__ import annotations

import logging
from datetime import datetime

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QCloseEvent, QKeySequence
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.application.use_cases.cancel_copy_job import CancelCopyJobUseCase
from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.application.use_cases.validate_copy_paths import ValidateCopyPathsUseCase
from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import CopyProgressEvent, CopyResult
from app.presentation.viewmodels.main_window_view_model import MainWindowViewModel
from app.presentation.workers.copy_worker import CopyWorker


class MainWindow(QMainWindow):
    """Primary desktop window for configuring and running copy jobs."""

    cancel_requested = pyqtSignal()

    def __init__(
        self,
        validator: ValidateCopyPathsUseCase,
        start_copy_job: StartCopyJobUseCase,
        cancel_copy_job: CancelCopyJobUseCase,
        logger: logging.Logger,
    ) -> None:
        super().__init__()
        self._validator = validator
        self._start_copy_job = start_copy_job
        self._cancel_copy_job = cancel_copy_job
        self._logger = logger
        self._view_model = MainWindowViewModel()
        self._latest_validation = self._validator.execute("", "")
        self._worker_thread: QThread | None = None
        self._worker: CopyWorker | None = None

        self.setWindowTitle("Robocopy Orchestrator")
        self.resize(1100, 760)
        self.setMinimumSize(920, 640)
        self._build_ui()
        self._create_shortcuts()
        self._connect_signals()
        self._refresh_validation()

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(28, 24, 28, 24)
        root_layout.setSpacing(18)

        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)
        title = QLabel("Robocopy Orchestrator")
        title.setObjectName("titleLabel")
        subtitle = QLabel(
            "Reliable Windows folder copy for heavy transfers with a clean UI, live logs, and safe cancellation."
        )
        subtitle.setObjectName("subtitleLabel")
        header_layout.addWidget(title)
        header_layout.addWidget(subtitle)
        root_layout.addLayout(header_layout)

        path_card = QFrame()
        path_card.setObjectName("card")
        path_layout = QGridLayout(path_card)
        path_layout.setContentsMargins(20, 20, 20, 20)
        path_layout.setHorizontalSpacing(12)
        path_layout.setVerticalSpacing(10)

        source_label = QLabel("&Source Folder")
        source_label.setObjectName("sectionLabel")
        self.source_input = QLineEdit()
        self.source_input.setPlaceholderText(r"Example: D:\Media\Archive")
        self.source_browse_button = QPushButton("Browse Source")

        destination_label = QLabel("&Destination Folder")
        destination_label.setObjectName("sectionLabel")
        self.destination_input = QLineEdit()
        self.destination_input.setPlaceholderText(r"Example: E:\Archive Backup")
        self.destination_browse_button = QPushButton("Browse Destination")

        source_label.setBuddy(self.source_input)
        destination_label.setBuddy(self.destination_input)

        self.source_feedback_label = QLabel("Select a source folder.")
        self.source_feedback_label.setObjectName("feedbackLabel")
        self.destination_feedback_label = QLabel("Select a destination folder.")
        self.destination_feedback_label.setObjectName("feedbackLabel")

        path_layout.addWidget(source_label, 0, 0)
        path_layout.addWidget(self.source_input, 1, 0)
        path_layout.addWidget(self.source_browse_button, 1, 1)
        path_layout.addWidget(self.source_feedback_label, 2, 0, 1, 2)

        path_layout.addWidget(destination_label, 3, 0)
        path_layout.addWidget(self.destination_input, 4, 0)
        path_layout.addWidget(self.destination_browse_button, 4, 1)
        path_layout.addWidget(self.destination_feedback_label, 5, 0, 1, 2)

        path_layout.setColumnStretch(0, 1)
        root_layout.addWidget(path_card)

        status_card = QFrame()
        status_card.setObjectName("card")
        status_layout = QGridLayout(status_card)
        status_layout.setContentsMargins(20, 18, 20, 18)
        status_layout.setHorizontalSpacing(14)
        status_layout.setVerticalSpacing(8)

        status_title = QLabel("Job Status")
        status_title.setObjectName("sectionLabel")
        self.status_badge = QLabel("Idle")
        self.status_badge.setObjectName("statusBadge")
        self.status_badge.setProperty("tone", "info")
        self.status_message_label = QLabel("Select a source and destination folder.")
        self.status_message_label.setWordWrap(True)
        self.status_message_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        log_label = QLabel("Job Log")
        log_label.setObjectName("metaLabel")
        self.current_log_label = QLabel("A job log path will appear here when a copy starts.")
        self.current_log_label.setObjectName("metaLabel")
        self.current_log_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.current_log_label.setWordWrap(True)

        status_layout.addWidget(status_title, 0, 0)
        status_layout.addWidget(self.status_badge, 0, 1, alignment=Qt.AlignmentFlag.AlignRight)
        status_layout.addWidget(self.status_message_label, 1, 0, 1, 2)
        status_layout.addWidget(log_label, 2, 0)
        status_layout.addWidget(self.current_log_label, 3, 0, 1, 2)
        root_layout.addWidget(status_card)

        progress_card = QFrame()
        progress_card.setObjectName("card")
        progress_layout = QVBoxLayout(progress_card)
        progress_layout.setContentsMargins(20, 18, 20, 18)
        progress_layout.setSpacing(10)

        progress_title = QLabel("Progress")
        progress_title.setObjectName("sectionLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_label = QLabel("Ready for a new copy job.")
        self.progress_label.setWordWrap(True)
        self.current_item_label = QLabel("No copy activity yet.")
        self.current_item_label.setObjectName("metaLabel")
        self.current_item_label.setWordWrap(True)

        progress_layout.addWidget(progress_title)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.progress_label)
        progress_layout.addWidget(self.current_item_label)
        root_layout.addWidget(progress_card)

        actions_layout = QHBoxLayout()
        actions_layout.setSpacing(12)
        self.start_button = QPushButton("Start Copy")
        self.start_button.setProperty("variant", "primary")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setProperty("variant", "danger")
        self.cancel_button.setEnabled(False)
        self.log_toggle_button = QToolButton()
        self.log_toggle_button.setCheckable(True)
        self.log_toggle_button.setChecked(True)
        self.log_toggle_button.setText("Hide Logs")
        actions_layout.addWidget(self.start_button)
        actions_layout.addWidget(self.cancel_button)
        actions_layout.addStretch(1)
        actions_layout.addWidget(self.log_toggle_button)
        root_layout.addLayout(actions_layout)

        self.log_panel = QFrame()
        self.log_panel.setObjectName("card")
        log_layout = QVBoxLayout(self.log_panel)
        log_layout.setContentsMargins(18, 18, 18, 18)
        log_layout.setSpacing(12)

        log_header = QLabel("Live Logs")
        log_header.setObjectName("sectionLabel")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.document().setMaximumBlockCount(5000)
        self.log_view.setPlaceholderText("Live robocopy output will appear here.")
        log_layout.addWidget(log_header)
        log_layout.addWidget(self.log_view)
        root_layout.addWidget(self.log_panel, stretch=1)

    def _create_shortcuts(self) -> None:
        browse_source_action = QAction(self)
        browse_source_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        browse_source_action.triggered.connect(self._browse_source)
        self.addAction(browse_source_action)

        browse_destination_action = QAction(self)
        browse_destination_action.setShortcut(QKeySequence("Ctrl+Shift+D"))
        browse_destination_action.triggered.connect(self._browse_destination)
        self.addAction(browse_destination_action)

    def _connect_signals(self) -> None:
        self.source_input.textChanged.connect(self._refresh_validation)
        self.destination_input.textChanged.connect(self._refresh_validation)
        self.source_browse_button.clicked.connect(self._browse_source)
        self.destination_browse_button.clicked.connect(self._browse_destination)
        self.start_button.clicked.connect(self._start_copy)
        self.cancel_button.clicked.connect(self._cancel_copy)
        self.log_toggle_button.toggled.connect(self._toggle_log_panel)

    def _browse_source(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Select Source Folder", self.source_input.text() or "")
        if directory:
            self.source_input.setText(directory)

    def _browse_destination(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            "Select Destination Folder",
            self.destination_input.text() or "",
        )
        if directory:
            self.destination_input.setText(directory)

    def _refresh_validation(self) -> None:
        self._latest_validation = self._validator.execute(self.source_input.text(), self.destination_input.text())
        self._view_model.apply_validation(self._latest_validation)
        self._render_state()

    def _start_copy(self) -> None:
        self._refresh_validation()
        if not self._latest_validation.can_start:
            self._show_message(
                title="Invalid Copy Job",
                text=self._latest_validation.first_error_message() or "Select valid source and destination folders.",
                icon=QMessageBox.Icon.Warning,
            )
            return

        create_destination = not self._latest_validation.destination_exists
        if create_destination:
            decision = QMessageBox.question(
                self,
                "Create Destination Folder",
                "The destination folder does not exist yet. Create it before starting the copy?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if decision != QMessageBox.StandardButton.Yes:
                return

        self.log_view.clear()
        self._append_log("Preparing copy job.")
        self._view_model.set_status(JobStatus.VALIDATING, "Preparing the copy job.", MessageLevel.INFO)
        self._render_state()

        self._worker_thread = QThread(self)
        self._worker = CopyWorker(
            start_copy_job=self._start_copy_job,
            cancel_copy_job=self._cancel_copy_job,
            source_text=self.source_input.text(),
            destination_text=self.destination_input.text(),
            create_destination=create_destination,
        )
        self._worker.moveToThread(self._worker_thread)

        self._worker_thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_worker_progress)
        self._worker.completed.connect(self._on_worker_completed)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.finished.connect(self._worker_thread.quit)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker_thread.finished.connect(self._on_worker_thread_finished)
        self._worker_thread.finished.connect(self._worker_thread.deleteLater)
        self.cancel_requested.connect(self._worker.request_cancel)
        self._worker_thread.start()

    def _cancel_copy(self) -> None:
        if self._worker is None:
            return
        self._logger.info("User requested copy cancellation from the UI.")
        self._append_log("Cancellation requested.")
        self._view_model.set_status(JobStatus.CANCELLING, "Stopping robocopy safely.", MessageLevel.WARNING)
        self._render_state()
        self.cancel_requested.emit()

    def _toggle_log_panel(self, visible: bool) -> None:
        self.log_panel.setVisible(visible)
        self.log_toggle_button.setText("Hide Logs" if visible else "Show Logs")

    def _on_worker_progress(self, event: CopyProgressEvent) -> None:
        self._view_model.apply_event(event)
        self._append_log(event.raw_line or event.message, level=event.level)
        self._render_state()

    def _on_worker_completed(self, result: CopyResult) -> None:
        self._view_model.apply_result(result)
        self._logger.info("Worker completed job %s", result.job_id)
        self._render_state()
        self._refresh_validation()

    def _on_worker_failed(self, message: str) -> None:
        self._logger.error("Worker failed: %s", message)
        self._append_log(message, level=MessageLevel.ERROR)
        self._view_model.set_status(JobStatus.FAILED, message, MessageLevel.ERROR)
        self._render_state()
        self._refresh_validation()
        self._show_message(title="Copy Failed", text=message, icon=QMessageBox.Icon.Critical)

    def _on_worker_thread_finished(self) -> None:
        self._worker = None
        self._worker_thread = None

    def _render_state(self) -> None:
        state = self._view_model.state
        self._apply_feedback_style(self.source_feedback_label, state.source_feedback, self._latest_validation.source.is_valid)
        self._apply_feedback_style(
            self.destination_feedback_label,
            state.destination_feedback,
            self._latest_validation.destination.is_valid,
        )

        self.status_badge.setText(state.status.value)
        self._set_badge_tone(state.status_level)
        self.status_message_label.setText(state.status_message)
        self.current_log_label.setText(state.current_log_path)

        if state.is_busy:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 1)
            self.progress_bar.setValue(1 if state.status in {JobStatus.COMPLETED, JobStatus.CANCELLED} else 0)

        progress_message = state.progress_message
        if state.last_percent is not None and state.status in {JobStatus.RUNNING, JobStatus.CANCELLING}:
            progress_message = f"{progress_message} Last reported file progress: {state.last_percent}%."
        self.progress_label.setText(progress_message)
        self.current_item_label.setText(state.current_item)

        is_editable = state.status not in {JobStatus.VALIDATING, JobStatus.RUNNING, JobStatus.CANCELLING}
        self.source_input.setEnabled(is_editable)
        self.destination_input.setEnabled(is_editable)
        self.source_browse_button.setEnabled(is_editable)
        self.destination_browse_button.setEnabled(is_editable)
        self.start_button.setEnabled(state.can_start)
        self.cancel_button.setEnabled(state.can_cancel)

    def _set_badge_tone(self, level: MessageLevel) -> None:
        self.status_badge.setProperty("tone", level.value)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        self.status_badge.update()

    @staticmethod
    def _apply_feedback_style(label: QLabel, message: str, is_valid: bool) -> None:
        label.setText(message)
        label.setStyleSheet(f"color: {'#8be0b4' if is_valid else '#f1b0b0'};")

    def _append_log(self, line: str, level: MessageLevel = MessageLevel.INFO) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        prefix = level.value.upper()
        self.log_view.appendPlainText(f"[{timestamp}] [{prefix}] {line}")
        scrollbar = self.log_view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _show_message(self, title: str, text: str, icon: QMessageBox.Icon) -> None:
        message_box = QMessageBox(self)
        message_box.setIcon(icon)
        message_box.setWindowTitle(title)
        message_box.setText(text)
        message_box.exec()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker_thread is not None and self._worker_thread.isRunning():
            choice = QMessageBox.question(
                self,
                "Copy Still Running",
                "A copy operation is still running. Cancel it and keep the window open until the process stops?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if choice == QMessageBox.StandardButton.Yes:
                self._cancel_copy()
            event.ignore()
            return
        super().closeEvent(event)
