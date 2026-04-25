"""Main desktop window for the Robocopy Orchestrator."""

from __future__ import annotations

from collections import deque
from dataclasses import replace
import logging
from pathlib import Path
from datetime import datetime

from PyQt6.QtCore import QMetaObject, QSignalBlocker, QThread, Qt, QTimer
from PyQt6.QtGui import QAction, QCloseEvent, QKeySequence, QTextOption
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
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QTableView,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.application.use_cases.inspect_folder import InspectFolderUseCase
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.execute_selective_copy import ExecuteSelectiveCopyUseCase
from app.application.use_cases.execute_selected_folder_copy import ExecuteSelectedFolderCopyUseCase
from app.application.use_cases.load_source_child_folders import LoadSourceChildFoldersUseCase
from app.application.use_cases.scan_for_duplicates import ScanForDuplicatesUseCase
from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.application.use_cases.start_delete_job import StartDeleteJobUseCase
from app.application.use_cases.validate_delete_target import ValidateDeleteTargetUseCase
from app.application.use_cases.validate_paths import ValidatePathsUseCase
from app.domain.enums import (
    DirectCopyEngine,
    DuplicateDetectionMode,
    FolderCopyStatus,
    JobStatus,
    MessageLevel,
    OperationMode,
    OverwritePolicy,
)
from app.domain.models import (
    CopyProfile,
    CopyProgressEvent,
    CopyResult,
    CopySelection,
    DeleteProfile,
    DeleteProgressEvent,
    DeleteResult,
    FolderDetails,
    ScanProgressEvent,
    ScanResult,
    SourceFolderItem,
)
from app.presentation.models.duplicate_results_filter_model import DuplicateResultsFilterModel
from app.presentation.models.duplicate_results_table_model import DuplicateResultsTableModel
from app.presentation.viewmodels.main_window_view_model import MainWindowViewModel
from app.presentation.workers.copy_worker import CopyWorker
from app.presentation.workers.delete_worker import DeleteWorker
from app.presentation.workers.duplicate_scan_worker import DuplicateScanWorker
from app.presentation.workers.folder_details_worker import FolderDetailsWorker
from app.presentation.workers.selected_folder_copy_worker import SelectedFolderCopyWorker
from app.presentation.workers.selective_copy_worker import SelectiveCopyWorker
from app.presentation.workers.source_folder_discovery_worker import SourceFolderDiscoveryWorker


class MainWindow(QMainWindow):
    """Primary desktop window for copy, review, and delete workflows."""

    _UI_FLUSH_INTERVAL_MS = 250
    _MAX_PENDING_LOG_LINES = 250
    _MAX_LOG_LINES_PER_FLUSH = 40
    _LARGE_ALLOCATION_UNIT_BYTES = 64 * 1024

    def __init__(
        self,
        validator: ValidatePathsUseCase,
        delete_validator: ValidateDeleteTargetUseCase,
        inspect_folder: InspectFolderUseCase,
        load_source_child_folders: LoadSourceChildFoldersUseCase,
        start_copy_job: StartCopyJobUseCase,
        start_delete_job: StartDeleteJobUseCase,
        scan_for_duplicates: ScanForDuplicatesUseCase,
        execute_selective_copy: ExecuteSelectiveCopyUseCase,
        execute_selected_folder_copy: ExecuteSelectedFolderCopyUseCase,
        cancel_active_operation: CancelActiveOperationUseCase,
        logger: logging.Logger,
    ) -> None:
        super().__init__()
        self._validator = validator
        self._delete_validator = delete_validator
        self._inspect_folder = inspect_folder
        self._load_source_child_folders = load_source_child_folders
        self._start_copy_job = start_copy_job
        self._start_delete_job = start_delete_job
        self._scan_for_duplicates = scan_for_duplicates
        self._execute_selective_copy = execute_selective_copy
        self._execute_selected_folder_copy = execute_selected_folder_copy
        self._cancel_active_operation_use_case = cancel_active_operation
        self._logger = logger
        self._view_model = MainWindowViewModel()
        self._latest_validation = self._validator.execute("", "")
        self._latest_delete_validation = self._delete_validator.execute("")
        self._scan_result: ScanResult | None = None
        self._scan_context: tuple[str, str, DuplicateDetectionMode] | None = None
        self._worker_thread: QThread | None = None
        self._worker: object | None = None
        self._active_operation_kind: str | None = None
        self._pending_render = False
        self._pending_log_lines: deque[tuple[str, MessageLevel]] = deque()
        self._pending_copy_event: CopyProgressEvent | None = None
        self._pending_delete_event: DeleteProgressEvent | None = None
        self._pending_scan_event: ScanProgressEvent | None = None
        self._dropped_log_line_count = 0
        self._source_folder_details: FolderDetails | None = None
        self._destination_folder_details: FolderDetails | None = None
        self._delete_folder_details: FolderDetails | None = None
        self._source_child_folders: tuple[SourceFolderItem, ...] = ()
        self._source_child_folder_error: str | None = None
        self._source_child_folder_thread: QThread | None = None
        self._source_child_folder_worker: SourceFolderDiscoveryWorker | None = None
        self._source_child_folder_pending = False
        self._source_child_folder_loading = False
        self._last_loaded_source_root: Path | None = None
        self._folder_copy_statuses: dict[str, FolderCopyStatus] = {}
        self._folder_detail_threads: dict[str, QThread | None] = {"source": None, "destination": None, "delete": None}
        self._folder_detail_workers: dict[str, FolderDetailsWorker | None] = {
            "source": None,
            "destination": None,
            "delete": None,
        }
        self._folder_detail_pending: dict[str, bool] = {"source": False, "destination": False, "delete": False}
        self._source_details_timer = QTimer(self)
        self._source_details_timer.setSingleShot(True)
        self._source_details_timer.setInterval(250)
        self._source_details_timer.timeout.connect(lambda: self._start_folder_details_worker("source"))
        self._destination_details_timer = QTimer(self)
        self._destination_details_timer.setSingleShot(True)
        self._destination_details_timer.setInterval(250)
        self._destination_details_timer.timeout.connect(lambda: self._start_folder_details_worker("destination"))
        self._delete_details_timer = QTimer(self)
        self._delete_details_timer.setSingleShot(True)
        self._delete_details_timer.setInterval(250)
        self._delete_details_timer.timeout.connect(lambda: self._start_folder_details_worker("delete"))
        self._source_child_folders_timer = QTimer(self)
        self._source_child_folders_timer.setSingleShot(True)
        self._source_child_folders_timer.setInterval(250)
        self._source_child_folders_timer.timeout.connect(self._start_source_child_folder_worker)
        self._ui_flush_timer = QTimer(self)
        self._ui_flush_timer.setSingleShot(True)
        self._ui_flush_timer.setInterval(self._UI_FLUSH_INTERVAL_MS)
        self._ui_flush_timer.timeout.connect(self._flush_pending_ui_updates)

        self._results_model = DuplicateResultsTableModel()
        self._filter_model = DuplicateResultsFilterModel()
        self._filter_model.setSourceModel(self._results_model)

        self.setWindowTitle("Robocopy Orchestrator")
        self.resize(1320, 920)
        self.setMinimumSize(1040, 760)
        self._build_ui()
        self._create_shortcuts()
        self._connect_signals()
        self.workflow_tabs.setCurrentWidget(self.copy_tab)
        self._set_mode(OperationMode.DIRECT_COPY)
        self._refresh_all_validation()

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("windowRoot")
        self.setCentralWidget(central)

        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)

        scroll_area = QScrollArea()
        scroll_area.setObjectName("windowScrollArea")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.viewport().setObjectName("windowViewport")

        content = QWidget()
        content.setObjectName("windowContent")
        scroll_area.setWidget(content)
        central_layout.addWidget(scroll_area)

        root_layout = QVBoxLayout(content)
        root_layout.setContentsMargins(28, 24, 28, 24)
        root_layout.setSpacing(18)

        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)
        title = QLabel("Robocopy Orchestrator")
        title.setObjectName("titleLabel")
        subtitle = QLabel(
            "Reliable Windows folder copy with direct robocopy, selected-folder copy, and a review-first duplicate-aware workflow."
        )
        subtitle.setObjectName("subtitleLabel")
        header_layout.addWidget(title)
        header_layout.addWidget(subtitle)
        root_layout.addLayout(header_layout)

        self.workflow_tabs = QTabWidget()
        self.workflow_tabs.setObjectName("workflowTabs")
        self.copy_tab = QWidget()
        copy_tab_layout = QVBoxLayout(self.copy_tab)
        copy_tab_layout.setContentsMargins(0, 0, 0, 0)
        copy_tab_layout.setSpacing(0)
        self.delete_tab = QWidget()
        delete_tab_layout = QVBoxLayout(self.delete_tab)
        delete_tab_layout.setContentsMargins(0, 0, 0, 0)
        delete_tab_layout.setSpacing(0)
        self.workflow_tabs.addTab(self.copy_tab, "Copy")
        self.workflow_tabs.addTab(self.delete_tab, "Delete")
        root_layout.addWidget(self.workflow_tabs)

        config_card = QFrame()
        config_card.setObjectName("card")
        config_layout = QGridLayout(config_card)
        config_layout.setContentsMargins(20, 20, 20, 20)
        config_layout.setHorizontalSpacing(12)
        config_layout.setVerticalSpacing(10)

        mode_label = QLabel("Operation Mode")
        mode_label.setObjectName("sectionLabel")
        self.operation_mode_combo = QComboBox()
        self.operation_mode_combo.addItem(OperationMode.DIRECT_COPY.value, OperationMode.DIRECT_COPY)
        self.operation_mode_combo.addItem(OperationMode.SELECTED_FOLDERS.value, OperationMode.SELECTED_FOLDERS)
        self.operation_mode_combo.addItem(OperationMode.DUPLICATE_AWARE.value, OperationMode.DUPLICATE_AWARE)

        self.detection_mode_label = QLabel("Duplicate Matching")
        self.detection_mode_label.setObjectName("sectionLabel")
        self.detection_mode_combo = QComboBox()
        self.detection_mode_combo.addItem("Path-aware (same relative path)", DuplicateDetectionMode.PATH_AWARE)
        self.detection_mode_combo.addItem("Global content search", DuplicateDetectionMode.GLOBAL_CONTENT)

        self.overwrite_policy_label = QLabel("Overwrite Policy")
        self.overwrite_policy_label.setObjectName("sectionLabel")
        self.overwrite_policy_combo = QComboBox()
        self.overwrite_policy_combo.addItem(OverwritePolicy.SKIP.value, OverwritePolicy.SKIP)
        self.overwrite_policy_combo.addItem(OverwritePolicy.OVERWRITE.value, OverwritePolicy.OVERWRITE)
        self.overwrite_policy_combo.addItem(OverwritePolicy.RENAME.value, OverwritePolicy.RENAME)

        self.parallel_copy_checkbox = QCheckBox("Enable Parallel Folder Copy")
        self.parallel_copy_checkbox.setChecked(True)
        self.parallel_workers_label = QLabel("Parallel Workers")
        self.parallel_workers_label.setObjectName("sectionLabel")
        self.parallel_workers_spin = QSpinBox()
        self.parallel_workers_spin.setRange(1, 16)
        self.parallel_workers_spin.setValue(4)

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
        self.source_feedback_label.setWordWrap(True)
        self.source_details_label = QLabel("Folder details will appear after you select an existing source folder.")
        self.source_details_label.setObjectName("metaLabel")
        self.source_details_label.setWordWrap(True)
        self.destination_feedback_label = QLabel("Select a destination folder.")
        self.destination_feedback_label.setObjectName("feedbackLabel")
        self.destination_feedback_label.setWordWrap(True)
        self.destination_details_label = QLabel("Folder details will appear after you select an existing destination folder.")
        self.destination_details_label.setObjectName("metaLabel")
        self.destination_details_label.setWordWrap(True)

        config_layout.addWidget(mode_label, 0, 0)
        config_layout.addWidget(self.operation_mode_combo, 1, 0)
        config_layout.addWidget(self.detection_mode_label, 0, 1)
        config_layout.addWidget(self.detection_mode_combo, 1, 1)
        config_layout.addWidget(self.overwrite_policy_label, 0, 2)
        config_layout.addWidget(self.overwrite_policy_combo, 1, 2)
        config_layout.addWidget(self.parallel_copy_checkbox, 2, 0, 1, 2)
        config_layout.addWidget(self.parallel_workers_label, 2, 2)
        config_layout.addWidget(self.parallel_workers_spin, 3, 2)

        config_layout.addWidget(source_label, 4, 0)
        config_layout.addWidget(self.source_input, 5, 0, 1, 2)
        config_layout.addWidget(self.source_browse_button, 5, 2)
        config_layout.addWidget(self.source_feedback_label, 6, 0, 1, 3)
        config_layout.addWidget(self.source_details_label, 7, 0, 1, 3)

        config_layout.addWidget(destination_label, 8, 0)
        config_layout.addWidget(self.destination_input, 9, 0, 1, 2)
        config_layout.addWidget(self.destination_browse_button, 9, 2)
        config_layout.addWidget(self.destination_feedback_label, 10, 0, 1, 3)
        config_layout.addWidget(self.destination_details_label, 11, 0, 1, 3)

        config_layout.setColumnStretch(0, 2)
        config_layout.setColumnStretch(1, 2)
        config_layout.setColumnStretch(2, 1)
        copy_tab_layout.addWidget(config_card)

        self.selected_folders_card = QFrame()
        self.selected_folders_card.setObjectName("card")
        selected_folders_layout = QVBoxLayout(self.selected_folders_card)
        selected_folders_layout.setContentsMargins(18, 18, 18, 18)
        selected_folders_layout.setSpacing(12)

        selected_folders_header = QLabel("Source Child Folders")
        selected_folders_header.setObjectName("sectionLabel")
        selected_folders_hint = QLabel(
            "Choose one or more immediate child folders from the selected source root. Only those folders will be copied."
        )
        selected_folders_hint.setObjectName("metaLabel")
        selected_folders_hint.setWordWrap(True)

        selected_folders_toolbar = QHBoxLayout()
        selected_folders_toolbar.setContentsMargins(0, 0, 0, 0)
        selected_folders_toolbar.setSpacing(10)
        self.select_all_folders_button = QPushButton("Select All")
        self.deselect_all_folders_button = QPushButton("Deselect All")
        self.refresh_folders_button = QPushButton("Refresh")
        selected_folders_toolbar.addWidget(self.select_all_folders_button)
        selected_folders_toolbar.addWidget(self.deselect_all_folders_button)
        selected_folders_toolbar.addWidget(self.refresh_folders_button)
        selected_folders_toolbar.addStretch(1)

        self.selected_folders_summary_label = QLabel("No folders selected.")
        self.selected_folders_summary_label.setObjectName("metaLabel")
        self.selected_folders_summary_label.setWordWrap(True)

        self.selected_folders_state_label = QLabel(
            "Select an existing source folder to load its immediate child folders."
        )
        self.selected_folders_state_label.setObjectName("metaLabel")
        self.selected_folders_state_label.setWordWrap(True)

        self.source_folders_tree = QTreeWidget()
        self.source_folders_tree.setAlternatingRowColors(True)
        self.source_folders_tree.setColumnCount(2)
        self.source_folders_tree.setHeaderLabels(["Folder", "Status"])
        self.source_folders_tree.setRootIsDecorated(False)
        self.source_folders_tree.setUniformRowHeights(True)
        self.source_folders_tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.source_folders_tree.setMinimumHeight(220)
        self.source_folders_tree.header().setStretchLastSection(False)
        self.source_folders_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.source_folders_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)

        selected_folders_layout.addWidget(selected_folders_header)
        selected_folders_layout.addWidget(selected_folders_hint)
        selected_folders_layout.addLayout(selected_folders_toolbar)
        selected_folders_layout.addWidget(self.selected_folders_summary_label)
        selected_folders_layout.addWidget(self.selected_folders_state_label)
        selected_folders_layout.addWidget(self.source_folders_tree)
        copy_tab_layout.addWidget(self.selected_folders_card)

        delete_card = QFrame()
        delete_card.setObjectName("card")
        delete_layout = QGridLayout(delete_card)
        delete_layout.setContentsMargins(20, 20, 20, 20)
        delete_layout.setHorizontalSpacing(12)
        delete_layout.setVerticalSpacing(10)

        delete_target_label = QLabel("&Delete Target")
        delete_target_label.setObjectName("sectionLabel")
        self.delete_target_input = QLineEdit()
        self.delete_target_input.setPlaceholderText(r"Example: D:\Archive\Old Backup or D:\Archive\old.log")
        self.delete_browse_folder_button = QPushButton("Browse Folder")
        self.delete_browse_file_button = QPushButton("Browse File")
        delete_target_label.setBuddy(self.delete_target_input)

        self.delete_target_feedback_label = QLabel("Select a file or folder to delete.")
        self.delete_target_feedback_label.setObjectName("feedbackLabel")
        self.delete_target_feedback_label.setWordWrap(True)
        self.delete_target_details_label = QLabel(
            "Delete details will appear after you select an existing file or folder."
        )
        self.delete_target_details_label.setObjectName("metaLabel")
        self.delete_target_details_label.setWordWrap(True)

        self.delete_root_checkbox = QCheckBox("Delete the selected folder itself")
        self.delete_root_checkbox.setChecked(True)
        self.parallel_delete_checkbox = QCheckBox("Enable Parallel Delete")
        self.parallel_delete_checkbox.setChecked(True)
        self.parallel_delete_workers_label = QLabel("Delete Workers")
        self.parallel_delete_workers_label.setObjectName("sectionLabel")
        self.parallel_delete_workers_spin = QSpinBox()
        self.parallel_delete_workers_spin.setRange(1, 16)
        self.parallel_delete_workers_spin.setValue(4)

        delete_hint_label = QLabel(
            "The delete workflow clears read-only attributes, retries transient Windows errors, "
            "and verifies the final state before reporting completion."
        )
        delete_hint_label.setObjectName("metaLabel")
        delete_hint_label.setWordWrap(True)

        delete_layout.addWidget(delete_target_label, 0, 0)
        delete_layout.addWidget(self.delete_target_input, 1, 0, 1, 2)
        delete_layout.addWidget(self.delete_browse_folder_button, 1, 2)
        delete_layout.addWidget(self.delete_browse_file_button, 1, 3)
        delete_layout.addWidget(self.delete_target_feedback_label, 2, 0, 1, 4)
        delete_layout.addWidget(self.delete_target_details_label, 3, 0, 1, 4)
        delete_layout.addWidget(self.delete_root_checkbox, 4, 0, 1, 2)
        delete_layout.addWidget(self.parallel_delete_checkbox, 4, 2, 1, 2)
        delete_layout.addWidget(self.parallel_delete_workers_label, 5, 2)
        delete_layout.addWidget(self.parallel_delete_workers_spin, 5, 3)
        delete_layout.addWidget(delete_hint_label, 6, 0, 1, 4)
        delete_layout.setColumnStretch(0, 2)
        delete_layout.setColumnStretch(1, 2)
        delete_layout.setColumnStretch(2, 1)
        delete_layout.setColumnStretch(3, 1)
        delete_tab_layout.addWidget(delete_card)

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
        self.current_log_label = QLabel("A job log path will appear here when an operation starts.")
        self.current_log_label.setObjectName("metaLabel")
        self.current_log_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.current_log_label.setWordWrap(True)

        status_layout.addWidget(status_title, 0, 0)
        status_layout.addWidget(self.status_badge, 0, 1, alignment=Qt.AlignmentFlag.AlignRight)
        status_layout.addWidget(self.status_message_label, 1, 0, 1, 2)
        status_layout.addWidget(log_label, 2, 0)
        status_layout.addWidget(self.current_log_label, 3, 0, 1, 2)
        root_layout.addWidget(status_card)

        self.summary_card = QFrame()
        self.summary_card.setObjectName("card")
        summary_layout = QGridLayout(self.summary_card)
        summary_layout.setContentsMargins(20, 18, 20, 18)
        summary_layout.setHorizontalSpacing(20)
        summary_layout.setVerticalSpacing(10)

        self.summary_labels: dict[str, QLabel] = {}
        summary_keys = (
            ("source", "Source Files"),
            ("destination", "Destination Files"),
            ("non_duplicate", "Non-Duplicates"),
            ("duplicate", "Duplicates"),
            ("conflict", "Conflicts"),
            ("unreadable", "Unreadable"),
            ("skipped", "Skipped"),
            ("elapsed", "Elapsed"),
        )
        for index, (key, caption) in enumerate(summary_keys):
            value_label = QLabel("-")
            value_label.setObjectName("summaryValue")
            caption_label = QLabel(caption)
            caption_label.setObjectName("summaryCaption")
            row = (index // 4) * 2
            column = index % 4
            summary_layout.addWidget(value_label, row, column)
            summary_layout.addWidget(caption_label, row + 1, column)
            self.summary_labels[key] = value_label
        root_layout.addWidget(self.summary_card)

        progress_card = QFrame()
        progress_card.setObjectName("card")
        progress_layout = QVBoxLayout(progress_card)
        progress_layout.setContentsMargins(20, 18, 20, 18)
        progress_layout.setSpacing(10)

        progress_header_layout = QHBoxLayout()
        progress_header_layout.setContentsMargins(0, 0, 0, 0)
        progress_header_layout.setSpacing(10)
        progress_title = QLabel("Progress")
        progress_title.setObjectName("sectionLabel")
        self.progress_details_toggle_button = QToolButton()
        self.progress_details_toggle_button.setCheckable(True)
        self.progress_details_toggle_button.setChecked(False)
        self.progress_details_toggle_button.setText("Show Details")
        self.progress_details_toggle_button.setArrowType(Qt.ArrowType.RightArrow)
        self.progress_details_toggle_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        progress_header_layout.addWidget(progress_title)
        progress_header_layout.addStretch(1)
        progress_header_layout.addWidget(self.progress_details_toggle_button)

        overall_label = QLabel("Overall Progress")
        overall_label.setObjectName("metaLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_label = QLabel("Ready for a new file operation.")
        self.progress_label.setWordWrap(True)
        self.progress_summary_label = QLabel("No copy metrics available yet.")
        self.progress_summary_label.setObjectName("metaLabel")
        self.progress_summary_label.setWordWrap(True)

        self.progress_details_widget = QWidget()
        progress_details_layout = QVBoxLayout(self.progress_details_widget)
        progress_details_layout.setContentsMargins(0, 0, 0, 0)
        progress_details_layout.setSpacing(8)

        self.file_progress_caption_label = QLabel("Current File")
        self.file_progress_caption_label.setObjectName("metaLabel")
        self.file_progress_bar = QProgressBar()
        self.file_progress_bar.setTextVisible(False)
        self.file_progress_label = QLabel("No file activity yet.")
        self.file_progress_label.setObjectName("metaLabel")
        self.file_progress_label.setWordWrap(True)

        self.folder_progress_caption_label = QLabel("Current Folder")
        self.folder_progress_caption_label.setObjectName("metaLabel")
        self.folder_progress_bar = QProgressBar()
        self.folder_progress_bar.setTextVisible(False)
        self.folder_progress_label = QLabel("No folder activity yet.")
        self.folder_progress_label.setObjectName("metaLabel")
        self.folder_progress_label.setWordWrap(True)

        self.current_folder_label = QLabel("No folder activity yet.")
        self.current_folder_label.setObjectName("metaLabel")
        self.current_folder_label.setWordWrap(True)
        self.current_item_label = QLabel("No file activity yet.")
        self.current_item_label.setObjectName("metaLabel")
        self.current_item_label.setWordWrap(True)
        self.progress_stats_label = QLabel("0 files processed.")
        self.progress_stats_label.setObjectName("metaLabel")
        self.progress_stats_label.setWordWrap(True)

        progress_details_layout.addWidget(self.file_progress_caption_label)
        progress_details_layout.addWidget(self.file_progress_bar)
        progress_details_layout.addWidget(self.file_progress_label)
        progress_details_layout.addWidget(self.folder_progress_caption_label)
        progress_details_layout.addWidget(self.folder_progress_bar)
        progress_details_layout.addWidget(self.folder_progress_label)
        progress_details_layout.addWidget(self.current_folder_label)
        progress_details_layout.addWidget(self.current_item_label)
        progress_details_layout.addWidget(self.progress_stats_label)
        self.progress_details_widget.setVisible(False)

        progress_layout.addLayout(progress_header_layout)
        progress_layout.addWidget(overall_label)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.progress_label)
        progress_layout.addWidget(self.progress_summary_label)
        progress_layout.addWidget(self.progress_details_widget)
        root_layout.addWidget(progress_card)

        actions_card = QFrame()
        actions_card.setObjectName("card")
        actions_layout = QHBoxLayout(actions_card)
        actions_layout.setContentsMargins(18, 14, 18, 14)
        actions_layout.setSpacing(12)

        self.direct_actions_widget = QWidget()
        direct_actions_layout = QHBoxLayout(self.direct_actions_widget)
        direct_actions_layout.setContentsMargins(0, 0, 0, 0)
        direct_actions_layout.setSpacing(12)
        self.start_button = QPushButton("Start Copy")
        self.start_button.setProperty("variant", "primary")
        direct_actions_layout.addWidget(self.start_button)

        self.selected_folder_actions_widget = QWidget()
        selected_folder_actions_layout = QHBoxLayout(self.selected_folder_actions_widget)
        selected_folder_actions_layout.setContentsMargins(0, 0, 0, 0)
        selected_folder_actions_layout.setSpacing(12)
        self.copy_selected_folders_button = QPushButton("Copy Selected Folders")
        self.copy_selected_folders_button.setProperty("variant", "primary")
        selected_folder_actions_layout.addWidget(self.copy_selected_folders_button)

        self.duplicate_actions_widget = QWidget()
        duplicate_actions_layout = QHBoxLayout(self.duplicate_actions_widget)
        duplicate_actions_layout.setContentsMargins(0, 0, 0, 0)
        duplicate_actions_layout.setSpacing(12)
        self.scan_button = QPushButton("Scan for Duplicates")
        self.scan_button.setProperty("variant", "primary")
        self.copy_selected_button = QPushButton("Copy Selected")
        self.copy_selected_button.setProperty("variant", "primary")
        self.select_non_duplicates_button = QPushButton("Select All Non-Duplicates")
        self.deselect_all_button = QPushButton("Deselect All")
        filter_label = QLabel("Filter")
        filter_label.setObjectName("metaLabel")
        self.filter_combo = QComboBox()
        self.filter_combo.addItems(["All", "Non-Duplicates", "Duplicates", "Conflicts", "Unreadable"])
        duplicate_actions_layout.addWidget(self.scan_button)
        duplicate_actions_layout.addWidget(self.copy_selected_button)
        duplicate_actions_layout.addWidget(self.select_non_duplicates_button)
        duplicate_actions_layout.addWidget(self.deselect_all_button)
        duplicate_actions_layout.addWidget(filter_label)
        duplicate_actions_layout.addWidget(self.filter_combo)

        self.delete_actions_widget = QWidget()
        delete_actions_layout = QHBoxLayout(self.delete_actions_widget)
        delete_actions_layout.setContentsMargins(0, 0, 0, 0)
        delete_actions_layout.setSpacing(12)
        self.delete_button = QPushButton("Start Delete")
        self.delete_button.setProperty("variant", "danger")
        delete_actions_layout.addWidget(self.delete_button)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setProperty("variant", "danger")
        self.log_toggle_button = QToolButton()
        self.log_toggle_button.setCheckable(True)
        self.log_toggle_button.setChecked(True)
        self.log_toggle_button.setText("Hide Logs")

        actions_layout.addWidget(self.direct_actions_widget)
        actions_layout.addWidget(self.selected_folder_actions_widget)
        actions_layout.addWidget(self.duplicate_actions_widget)
        actions_layout.addWidget(self.delete_actions_widget)
        actions_layout.addStretch(1)
        actions_layout.addWidget(self.cancel_button)
        actions_layout.addWidget(self.log_toggle_button)
        root_layout.addWidget(actions_card)

        self.results_card = QFrame()
        self.results_card.setObjectName("card")
        results_layout = QVBoxLayout(self.results_card)
        results_layout.setContentsMargins(18, 18, 18, 18)
        results_layout.setSpacing(12)

        results_header = QLabel("Duplicate Review")
        results_header.setObjectName("sectionLabel")
        results_hint = QLabel(
            "Review the scan results, keep the default non-duplicate selection, and copy only what you approve."
        )
        results_hint.setObjectName("metaLabel")
        self.results_table = QTableView()
        self.results_table.setModel(self._filter_model)
        self.results_table.setAlternatingRowColors(True)
        self.results_table.setSortingEnabled(False)
        self.results_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.results_table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.results_table.setEditTriggers(QTableView.EditTrigger.SelectedClicked)
        self.results_table.setMinimumHeight(280)
        self.results_table.verticalHeader().setVisible(False)
        header = self.results_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)

        results_layout.addWidget(results_header)
        results_layout.addWidget(results_hint)
        results_layout.addWidget(self.results_table)
        root_layout.addWidget(self.results_card, stretch=1)

        self.log_panel = QFrame()
        self.log_panel.setObjectName("card")
        log_layout = QVBoxLayout(self.log_panel)
        log_layout.setContentsMargins(18, 18, 18, 18)
        log_layout.setSpacing(12)

        log_header = QLabel("Live Logs")
        log_header.setObjectName("sectionLabel")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setUndoRedoEnabled(False)
        self.log_view.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.log_view.document().setMaximumBlockCount(5000)
        self.log_view.setPlaceholderText("Live robocopy, scan, and selective copy output will appear here.")
        self.log_view.setMinimumHeight(140)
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
        self.source_input.textChanged.connect(self._on_source_changed)
        self.destination_input.textChanged.connect(self._on_destination_changed)
        self.delete_target_input.textChanged.connect(self._on_delete_target_changed)
        self.workflow_tabs.currentChanged.connect(self._on_workflow_tab_changed)
        self.operation_mode_combo.currentIndexChanged.connect(self._on_operation_mode_changed)
        self.detection_mode_combo.currentIndexChanged.connect(self._on_detection_mode_changed)
        self.overwrite_policy_combo.currentIndexChanged.connect(self._render_state)
        self.parallel_copy_checkbox.toggled.connect(self._render_state)
        self.parallel_workers_spin.valueChanged.connect(self._render_state)
        self.parallel_delete_checkbox.toggled.connect(self._render_state)
        self.parallel_delete_workers_spin.valueChanged.connect(self._render_state)
        self.delete_root_checkbox.toggled.connect(self._render_state)
        self.source_browse_button.clicked.connect(self._browse_source)
        self.destination_browse_button.clicked.connect(self._browse_destination)
        self.delete_browse_folder_button.clicked.connect(self._browse_delete_target_folder)
        self.delete_browse_file_button.clicked.connect(self._browse_delete_target_file)
        self.start_button.clicked.connect(self._start_direct_copy)
        self.copy_selected_folders_button.clicked.connect(self._start_selected_folder_copy)
        self.delete_button.clicked.connect(self._start_delete_operation)
        self.scan_button.clicked.connect(self._start_duplicate_scan)
        self.copy_selected_button.clicked.connect(self._start_selective_copy)
        self.select_all_folders_button.clicked.connect(self._select_all_source_folders)
        self.deselect_all_folders_button.clicked.connect(self._deselect_all_source_folders)
        self.refresh_folders_button.clicked.connect(self._refresh_source_child_folders)
        self.select_non_duplicates_button.clicked.connect(self._select_all_non_duplicates)
        self.deselect_all_button.clicked.connect(self._deselect_all)
        self.filter_combo.currentTextChanged.connect(self._filter_model.set_filter_name)
        self.cancel_button.clicked.connect(self._cancel_active_operation)
        self.log_toggle_button.toggled.connect(self._toggle_log_panel)
        self.progress_details_toggle_button.toggled.connect(self._toggle_progress_details)
        self.source_folders_tree.itemChanged.connect(self._on_source_folder_item_changed)
        self._results_model.selection_changed.connect(self._render_state)

    def _browse_source(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Select Source Folder", self.source_input.text() or "")
        if directory:
            self.source_input.setText(directory)

    def _browse_destination(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Select Destination Folder", self.destination_input.text() or "")
        if directory:
            self.destination_input.setText(directory)

    def _browse_delete_target_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Select Folder To Delete", self.delete_target_input.text() or "")
        if directory:
            self.delete_target_input.setText(directory)

    def _browse_delete_target_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "Select File To Delete", self.delete_target_input.text() or "")
        if file_path:
            self.delete_target_input.setText(file_path)

    def _on_source_changed(self) -> None:
        self._refresh_validation()
        self._invalidate_scan_result_if_stale()
        self._schedule_folder_details_refresh("source")
        self._schedule_source_child_folders_refresh(reset_selection=True)

    def _on_destination_changed(self) -> None:
        self._refresh_validation()
        self._invalidate_scan_result_if_stale()
        self._schedule_folder_details_refresh("destination")

    def _on_delete_target_changed(self) -> None:
        self._refresh_delete_validation()
        self._schedule_folder_details_refresh("delete")

    def _on_operation_mode_changed(self) -> None:
        mode = self.operation_mode_combo.currentData()
        if isinstance(mode, OperationMode):
            self._set_mode(mode)
        if mode == OperationMode.SELECTED_FOLDERS:
            self._schedule_source_child_folders_refresh(reset_selection=False)
        self._render_state()

    def _on_workflow_tab_changed(self) -> None:
        self._render_state()

    def _on_detection_mode_changed(self) -> None:
        self._invalidate_scan_result_if_stale(force=True)
        self._render_state()

    def _refresh_all_validation(self) -> None:
        self._latest_validation = self._validator.execute(self.source_input.text(), self.destination_input.text())
        self._view_model.apply_validation(self._latest_validation)
        self._latest_delete_validation = self._delete_validator.execute(self.delete_target_input.text())
        self._render_state()

    def _refresh_validation(self) -> None:
        self._latest_validation = self._validator.execute(self.source_input.text(), self.destination_input.text())
        self._view_model.apply_validation(self._latest_validation)
        self._render_state()

    def _refresh_delete_validation(self, *, render: bool = True) -> None:
        self._latest_delete_validation = self._delete_validator.execute(self.delete_target_input.text())
        if render:
            self._render_state()

    def _start_direct_copy(self) -> None:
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

        if self._destination_has_large_allocation_unit():
            decision = QMessageBox.question(
                self,
                "Large Destination Allocation Unit",
                self._large_allocation_unit_warning_text(),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if decision != QMessageBox.StandardButton.Yes:
                return

        self.log_view.clear()
        self._reset_pending_ui_state()
        self._append_log("Preparing direct copy job.")
        self._view_model.set_status(JobStatus.VALIDATING, "Preparing the direct copy job.", MessageLevel.INFO)
        self._render_state()

        worker = CopyWorker(
            start_copy_job=self._start_copy_job,
            cancel_copy_job=self._cancel_active_operation_use_case,
            source_text=self.source_input.text(),
            destination_text=self.destination_input.text(),
            create_destination=create_destination,
            profile=self._current_copy_profile(),
        )
        self._start_worker(worker, kind="direct-copy")

    def _start_delete_operation(self) -> None:
        self._refresh_delete_validation()
        if not self._latest_delete_validation.can_start or self._latest_delete_validation.normalized_target is None:
            self._show_message(
                title="Invalid Delete Request",
                text=self._latest_delete_validation.first_error_message() or "Select a valid file or folder to delete.",
                icon=QMessageBox.Icon.Warning,
            )
            return

        target_path = self._latest_delete_validation.normalized_target
        delete_profile = self._current_delete_profile()
        if self._latest_delete_validation.is_directory and not delete_profile.delete_root:
            confirmation_text = (
                "This will permanently delete every file and subfolder inside:\n\n"
                f"{target_path}\n\n"
                "The selected folder itself will be kept."
            )
        else:
            confirmation_text = (
                "This will permanently delete the selected path:\n\n"
                f"{target_path}\n\n"
                "This action cannot be undone."
            )
        decision = QMessageBox.question(
            self,
            "Confirm Delete",
            confirmation_text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if decision != QMessageBox.StandardButton.Yes:
            return

        self.log_view.clear()
        self._reset_pending_ui_state()
        self._append_log("Preparing delete job.", level=MessageLevel.WARNING)
        self._view_model.set_status(JobStatus.VALIDATING, "Preparing the delete job.", MessageLevel.WARNING)
        self._render_state()

        worker = DeleteWorker(
            start_delete_job=self._start_delete_job,
            cancel_active_operation=self._cancel_active_operation_use_case,
            target_text=self.delete_target_input.text(),
            profile=delete_profile,
        )
        self._start_worker(worker, kind="delete")

    def _start_duplicate_scan(self) -> None:
        self._refresh_validation()
        if not self._latest_validation.can_start:
            self._show_message(
                title="Invalid Scan Request",
                text=self._latest_validation.first_error_message() or "Select valid source and destination folders.",
                icon=QMessageBox.Icon.Warning,
            )
            return

        self.log_view.clear()
        self._reset_pending_ui_state()
        self._results_model.clear()
        self._scan_result = None
        self._append_log("Preparing duplicate-aware scan.")
        self._view_model.set_status(JobStatus.VALIDATING, "Preparing the duplicate-aware scan.", MessageLevel.INFO)
        self._reset_summary()
        self._render_state()

        worker = DuplicateScanWorker(
            scan_for_duplicates=self._scan_for_duplicates,
            cancel_active_operation=self._cancel_active_operation_use_case,
            source_text=self.source_input.text(),
            destination_text=self.destination_input.text(),
            detection_mode=self._selected_detection_mode(),
        )
        self._start_worker(worker, kind="scan")

    def _start_selected_folder_copy(self) -> None:
        self._refresh_validation()
        if not self._latest_validation.source.is_valid or self._latest_validation.normalized_source is None:
            self._show_message(
                title="Invalid Source Folder",
                text=self._latest_validation.source.message,
                icon=QMessageBox.Icon.Warning,
            )
            return
        if not self._latest_validation.destination.is_valid or self._latest_validation.normalized_destination is None:
            self._show_message(
                title="Invalid Destination Folder",
                text=self._latest_validation.destination.message,
                icon=QMessageBox.Icon.Warning,
            )
            return
        if not self._latest_validation.destination_exists:
            self._show_message(
                title="Destination Required",
                text="The destination folder must already exist before copying selected folders.",
                icon=QMessageBox.Icon.Warning,
            )
            return

        selected_folders = self._selected_source_folders()
        if not selected_folders:
            self._show_message(
                title="No Folders Selected",
                text="Select at least one source child folder before starting the copy.",
                icon=QMessageBox.Icon.Warning,
            )
            return

        self.log_view.clear()
        self._reset_pending_ui_state()
        self._prepare_selected_folder_statuses(selected_folders)
        self._append_log("Preparing selected-folder robocopy session.")
        self._view_model.set_status(
            JobStatus.BUILDING_COPY_PLAN,
            "Preparing the selected-folder copy plan.",
            MessageLevel.INFO,
        )
        self._render_state()

        worker = SelectedFolderCopyWorker(
            execute_selected_folder_copy=self._execute_selected_folder_copy,
            cancel_active_operation=self._cancel_active_operation_use_case,
            source_text=self.source_input.text(),
            destination_text=self.destination_input.text(),
            selected_folders=selected_folders,
        )
        self._start_worker(worker, kind="selected-folder-copy")

    def _start_selective_copy(self) -> None:
        if self._scan_result is None or not self._results_model.selected_count():
            return

        selection = CopySelection(
            selected_items=self._results_model.selected_items(),
            destination_root=self._latest_validation.normalized_destination or Path(self.destination_input.text()),
            overwrite_policy=self._selected_overwrite_policy(),
        )
        self._append_log("Building selective copy plan from reviewed scan results.")
        self._view_model.set_status(JobStatus.BUILDING_COPY_PLAN, "Building the selective copy plan.", MessageLevel.INFO)
        self._render_state()

        worker = SelectiveCopyWorker(
            execute_selective_copy=self._execute_selective_copy,
            cancel_active_operation=self._cancel_active_operation_use_case,
            selection=selection,
        )
        self._start_worker(worker, kind="selective-copy")

    def _start_worker(self, worker: object, kind: str) -> None:
        self._worker_thread = QThread(self)
        self._worker = worker
        self._active_operation_kind = kind
        assert self._worker_thread is not None
        worker.moveToThread(self._worker_thread)
        self._worker_thread.started.connect(worker.run)
        worker.progress.connect(self._on_worker_progress)
        worker.completed.connect(self._on_worker_completed)
        if hasattr(worker, "cancelled"):
            worker.cancelled.connect(self._on_worker_cancelled)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._worker_thread.quit)
        worker.finished.connect(worker.deleteLater)
        self._worker_thread.finished.connect(self._on_worker_thread_finished)
        self._worker_thread.finished.connect(self._worker_thread.deleteLater)
        self._worker_thread.start()

    def _cancel_active_operation(self) -> None:
        if self._worker is None:
            return
        self._logger.info("User requested cancellation from the UI.")
        self._append_log("Cancellation requested.", level=MessageLevel.WARNING)
        self._view_model.set_status(JobStatus.CANCELLING, "Stopping the active operation safely.", MessageLevel.WARNING)
        self._render_state()
        QMetaObject.invokeMethod(self._worker, "request_cancel", Qt.ConnectionType.QueuedConnection)

    def _toggle_log_panel(self, visible: bool) -> None:
        self.log_panel.setVisible(visible)
        self.log_toggle_button.setText("Hide Logs" if visible else "Show Logs")

    def _toggle_progress_details(self, visible: bool) -> None:
        self.progress_details_widget.setVisible(visible)
        self.progress_details_toggle_button.setText("Hide Details" if visible else "Show Details")
        self.progress_details_toggle_button.setArrowType(
            Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow
        )

    def _schedule_folder_details_refresh(self, role: str) -> None:
        self._folder_detail_pending[role] = True
        if role == "source":
            timer = self._source_details_timer
        elif role == "destination":
            timer = self._destination_details_timer
        else:
            timer = self._delete_details_timer
        timer.start()

    def _start_folder_details_worker(self, role: str) -> None:
        if self._folder_detail_threads[role] is not None:
            return

        existing_path = self._folder_details_path_for_role(role)
        self._folder_detail_pending[role] = False
        if existing_path is None:
            if role == "source":
                self._source_folder_details = None
            elif role == "destination":
                self._destination_folder_details = None
            else:
                self._delete_folder_details = None
            self._render_state()
            return

        worker = FolderDetailsWorker(role=role, path_text=str(existing_path), inspect_folder=self._inspect_folder)
        thread = QThread(self)
        self._folder_detail_workers[role] = worker
        self._folder_detail_threads[role] = thread
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._on_folder_details_completed)
        worker.failed.connect(self._on_folder_details_failed)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda role=role: self._on_folder_details_thread_finished(role))
        thread.start()

    def _on_folder_details_completed(self, role: str, details: FolderDetails) -> None:
        active_path = self._folder_details_path_for_role(role)
        if active_path is None or active_path != details.path:
            return
        if role == "source":
            self._source_folder_details = details
        elif role == "destination":
            self._destination_folder_details = details
        else:
            self._delete_folder_details = details
        self._render_state()

    def _on_folder_details_failed(self, role: str, _message: str) -> None:
        if role == "source":
            self._source_folder_details = None
        elif role == "destination":
            self._destination_folder_details = None
        else:
            self._delete_folder_details = None
        self._render_state()

    def _on_folder_details_thread_finished(self, role: str) -> None:
        self._folder_detail_workers[role] = None
        self._folder_detail_threads[role] = None
        if self._folder_detail_pending[role]:
            self._start_folder_details_worker(role)

    def _folder_details_path_for_role(self, role: str) -> Path | None:
        if role == "source":
            if self._latest_validation.source.is_valid and self._latest_validation.normalized_source is not None:
                return self._latest_validation.normalized_source
            return None
        if role == "delete":
            if (
                self._latest_delete_validation.can_start
                and self._latest_delete_validation.is_directory
                and self._latest_delete_validation.normalized_target is not None
            ):
                return self._latest_delete_validation.normalized_target
            return None
        if (
            self._latest_validation.destination.is_valid
            and self._latest_validation.destination_exists
            and self._latest_validation.normalized_destination is not None
        ):
            return self._latest_validation.normalized_destination
        return None

    def _refresh_source_child_folders(self) -> None:
        self._schedule_source_child_folders_refresh(reset_selection=False, force=True)

    def _schedule_source_child_folders_refresh(self, *, reset_selection: bool, force: bool = False) -> None:
        normalized_source = self._latest_validation.normalized_source
        if not self._latest_validation.source.is_valid or normalized_source is None:
            self._source_child_folder_loading = False
            self._source_child_folder_pending = False
            self._source_child_folders = ()
            self._folder_copy_statuses.clear()
            self._last_loaded_source_root = None
            self._source_child_folder_error = self._latest_validation.source.message
            self._refresh_source_folder_tree()
            self._render_state()
            return

        same_source = self._last_loaded_source_root == normalized_source
        if reset_selection or not same_source:
            self._source_child_folders = ()
            self._folder_copy_statuses.clear()
            self._refresh_source_folder_tree()

        if (
            not force
            and same_source
            and (self._source_child_folders or self._source_child_folder_error)
            and self._source_child_folder_thread is None
        ):
            self._render_state()
            return

        self._source_child_folder_pending = True
        self._source_child_folder_loading = True
        self._source_child_folder_error = None
        if self._selected_operation_mode() == OperationMode.SELECTED_FOLDERS and not self._view_model.state.is_busy:
            self._view_model.set_status(JobStatus.LOADING_FOLDERS, "Loading immediate child folders.", MessageLevel.INFO)
        if self._source_child_folder_worker is not None:
            QMetaObject.invokeMethod(self._source_child_folder_worker, "request_cancel", Qt.ConnectionType.QueuedConnection)
        self._source_child_folders_timer.start()
        self._render_state()

    def _start_source_child_folder_worker(self) -> None:
        if self._source_child_folder_thread is not None:
            return
        if not self._latest_validation.source.is_valid or self._latest_validation.normalized_source is None:
            self._source_child_folder_loading = False
            self._source_child_folder_pending = False
            self._render_state()
            return

        self._source_child_folder_pending = False
        worker = SourceFolderDiscoveryWorker(
            load_source_child_folders=self._load_source_child_folders,
            source_text=str(self._latest_validation.normalized_source),
        )
        thread = QThread(self)
        self._source_child_folder_worker = worker
        self._source_child_folder_thread = thread
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._on_source_child_folders_loaded)
        worker.failed.connect(self._on_source_child_folders_failed)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_source_child_folder_thread_finished)
        thread.start()

    def _on_source_child_folders_loaded(self, folders: tuple[SourceFolderItem, ...]) -> None:
        selected_keys = {self._source_folder_key(item) for item in self._selected_source_folders()}
        self._source_child_folders = tuple(
            replace(folder, selected=self._source_folder_key(folder) in selected_keys) for folder in folders
        )
        loaded_keys = {self._source_folder_key(folder) for folder in self._source_child_folders}
        self._folder_copy_statuses = {
            key: status for key, status in self._folder_copy_statuses.items() if key in loaded_keys
        }
        self._source_child_folder_error = None
        self._source_child_folder_loading = False
        self._last_loaded_source_root = self._latest_validation.normalized_source
        self._refresh_source_folder_tree()
        if self._selected_operation_mode() == OperationMode.SELECTED_FOLDERS and not self._view_model.state.is_busy:
            message = (
                "No immediate child folders were found in the selected source."
                if not folders
                else f"Loaded {len(folders)} immediate child folder(s)."
            )
            self._view_model.set_status(JobStatus.FOLDERS_LOADED, message, MessageLevel.INFO)
        self._render_state()

    def _on_source_child_folders_failed(self, message: str) -> None:
        self._source_child_folders = ()
        self._folder_copy_statuses.clear()
        self._source_child_folder_error = message
        self._source_child_folder_loading = False
        self._last_loaded_source_root = None
        self._refresh_source_folder_tree()
        if self._selected_operation_mode() == OperationMode.SELECTED_FOLDERS and not self._view_model.state.is_busy:
            self._view_model.apply_failed(JobStatus.FAILED, message)
        self._render_state()

    def _on_source_child_folder_thread_finished(self) -> None:
        self._source_child_folder_worker = None
        self._source_child_folder_thread = None
        if self._source_child_folder_pending:
            self._start_source_child_folder_worker()

    def _refresh_source_folder_tree(self) -> None:
        blocker = QSignalBlocker(self.source_folders_tree)
        self.source_folders_tree.clear()
        for folder in self._source_child_folders:
            tree_item = QTreeWidgetItem(self.source_folders_tree)
            tree_item.setText(0, folder.name)
            tree_item.setText(1, self._source_folder_status_text(folder))
            tree_item.setData(0, Qt.ItemDataRole.UserRole, str(folder.absolute_path))
            tree_item.setFlags(tree_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            tree_item.setCheckState(
                0,
                Qt.CheckState.Checked if folder.selected else Qt.CheckState.Unchecked,
            )
        del blocker

    def _refresh_source_folder_status_labels(self) -> None:
        for row in range(self.source_folders_tree.topLevelItemCount()):
            tree_item = self.source_folders_tree.topLevelItem(row)
            if tree_item is None:
                continue
            folder_key = str(tree_item.data(0, Qt.ItemDataRole.UserRole) or "").lower()
            folder = next((item for item in self._source_child_folders if self._source_folder_key(item) == folder_key), None)
            if folder is None:
                continue
            tree_item.setText(1, self._source_folder_status_text(folder))

    def _on_source_folder_item_changed(self, tree_item: QTreeWidgetItem, _column: int) -> None:
        folder_key = str(tree_item.data(0, Qt.ItemDataRole.UserRole) or "").lower()
        if not folder_key:
            return

        is_selected = tree_item.checkState(0) == Qt.CheckState.Checked
        updated_items: list[SourceFolderItem] = []
        updated_folder: SourceFolderItem | None = None
        for folder in self._source_child_folders:
            if self._source_folder_key(folder) == folder_key:
                updated_folder = replace(folder, selected=is_selected)
                updated_items.append(updated_folder)
            else:
                updated_items.append(folder)
        self._source_child_folders = tuple(updated_items)
        if not self._view_model.state.is_busy:
            self._folder_copy_statuses.pop(folder_key, None)
        if updated_folder is not None:
            tree_item.setText(1, self._source_folder_status_text(updated_folder))
        self._render_state()

    def _select_all_source_folders(self) -> None:
        self._set_all_source_folder_selection(True)

    def _deselect_all_source_folders(self) -> None:
        self._set_all_source_folder_selection(False)

    def _set_all_source_folder_selection(self, selected: bool) -> None:
        blocker = QSignalBlocker(self.source_folders_tree)
        updated_items: list[SourceFolderItem] = []
        for folder in self._source_child_folders:
            if not self._view_model.state.is_busy:
                self._folder_copy_statuses.pop(self._source_folder_key(folder), None)
            updated_items.append(replace(folder, selected=selected))
        self._source_child_folders = tuple(updated_items)
        for row in range(self.source_folders_tree.topLevelItemCount()):
            tree_item = self.source_folders_tree.topLevelItem(row)
            if tree_item is None:
                continue
            tree_item.setCheckState(0, Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        del blocker
        self._refresh_source_folder_status_labels()
        self._render_state()

    def _selected_source_folders(self) -> tuple[SourceFolderItem, ...]:
        return tuple(folder for folder in self._source_child_folders if folder.selected)

    def _prepare_selected_folder_statuses(self, selected_folders: tuple[SourceFolderItem, ...]) -> None:
        self._folder_copy_statuses = {
            self._source_folder_key(folder): FolderCopyStatus.PENDING for folder in selected_folders
        }
        self._refresh_source_folder_status_labels()

    def _apply_selected_folder_progress(self, event: CopyProgressEvent) -> None:
        if self._active_operation_kind != "selected-folder-copy" or not event.current_folder:
            return

        message = event.message.lower()
        if event.level == MessageLevel.ERROR:
            status = FolderCopyStatus.FAILED
        elif "skipped folder" in message:
            status = FolderCopyStatus.SKIPPED
        elif "cancelled" in message:
            status = FolderCopyStatus.CANCELLED
        elif "completed" in message:
            status = FolderCopyStatus.COMPLETED
        else:
            status = FolderCopyStatus.RUNNING

        for folder in self._source_child_folders:
            if folder.name == event.current_folder:
                self._folder_copy_statuses[self._source_folder_key(folder)] = status
                break
        self._refresh_source_folder_status_labels()

    def _finalize_selected_folder_statuses(self, result: CopyResult) -> None:
        if self._active_operation_kind != "selected-folder-copy":
            return
        if result.status == JobStatus.CANCELLED:
            for folder in self._selected_source_folders():
                folder_key = self._source_folder_key(folder)
                if self._folder_copy_statuses.get(folder_key) in {None, FolderCopyStatus.PENDING, FolderCopyStatus.RUNNING}:
                    self._folder_copy_statuses[folder_key] = FolderCopyStatus.CANCELLED
        self._refresh_source_folder_status_labels()

    def _source_folder_status_text(self, folder: SourceFolderItem) -> str:
        status = self._folder_copy_statuses.get(self._source_folder_key(folder))
        if status is not None:
            return status.value
        return "Selected" if folder.selected else "Not Selected"

    @staticmethod
    def _source_folder_key(folder: SourceFolderItem) -> str:
        return str(folder.absolute_path).lower()

    def _selected_folders_state_text(self) -> str:
        if not self._latest_validation.source.is_valid:
            return self._latest_validation.source.message
        if self._source_child_folder_loading:
            return "Loading immediate child folders..."
        if self._source_child_folder_error:
            return self._source_child_folder_error
        if not self._source_child_folders:
            return "No immediate child folders were found in the selected source."
        return "Choose the child folders you want to copy."

    def _selected_folders_summary_text(self) -> str:
        total_folders = len(self._source_child_folders)
        selected_folders = len(self._selected_source_folders())
        if not total_folders:
            return "No folders selected."

        status_counts: dict[FolderCopyStatus, int] = {}
        for status in self._folder_copy_statuses.values():
            status_counts[status] = status_counts.get(status, 0) + 1

        summary_parts = [f"{selected_folders} of {total_folders} folders selected."]
        if status_counts.get(FolderCopyStatus.COMPLETED):
            summary_parts.append(f"{status_counts[FolderCopyStatus.COMPLETED]} completed")
        if status_counts.get(FolderCopyStatus.FAILED):
            summary_parts.append(f"{status_counts[FolderCopyStatus.FAILED]} failed")
        if status_counts.get(FolderCopyStatus.CANCELLED):
            summary_parts.append(f"{status_counts[FolderCopyStatus.CANCELLED]} cancelled")
        if status_counts.get(FolderCopyStatus.SKIPPED):
            summary_parts.append(f"{status_counts[FolderCopyStatus.SKIPPED]} skipped")
        return " | ".join(summary_parts)

    def _select_all_non_duplicates(self) -> None:
        self._results_model.select_all_non_duplicates()

    def _deselect_all(self) -> None:
        self._results_model.deselect_all()

    def _on_worker_progress(self, event: object) -> None:
        if isinstance(event, ScanProgressEvent):
            self._pending_scan_event = event
            self._append_log(event.message, level=event.level)
        elif isinstance(event, CopyProgressEvent):
            self._apply_selected_folder_progress(event)
            self._pending_copy_event = event
            self._append_log(event.raw_line or event.message, level=event.level)
        elif isinstance(event, DeleteProgressEvent):
            self._pending_delete_event = event
            self._append_log(event.raw_line or event.message, level=event.level)
        self._schedule_ui_flush()

    def _on_worker_completed(self, payload: object) -> None:
        self._pending_copy_event = None
        self._pending_delete_event = None
        self._pending_scan_event = None
        if isinstance(payload, ScanResult):
            self._scan_result = payload
            self._results_model.set_scan_result(payload)
            self._scan_context = self._current_scan_context()
            self._view_model.apply_scan_result(payload)
            self._update_summary(payload)
        elif isinstance(payload, CopyResult):
            copied_files = payload.copied_files
            self._view_model.apply_copy_result(payload)
            self._finalize_selected_folder_statuses(payload)
            if self._active_operation_kind == "selective-copy" and copied_files > 0:
                self._invalidate_scan_result(force=True)
        elif isinstance(payload, DeleteResult):
            self._view_model.apply_delete_result(payload)
        self._flush_pending_ui_updates()
        self._refresh_all_validation()

    def _on_worker_cancelled(self, message: str) -> None:
        self._logger.info("Worker cancelled: %s", message)
        self._pending_copy_event = None
        self._pending_delete_event = None
        self._pending_scan_event = None
        if self._active_operation_kind == "selected-folder-copy":
            for folder in self._selected_source_folders():
                folder_key = self._source_folder_key(folder)
                if self._folder_copy_statuses.get(folder_key) in {None, FolderCopyStatus.PENDING, FolderCopyStatus.RUNNING}:
                    self._folder_copy_statuses[folder_key] = FolderCopyStatus.CANCELLED
            self._refresh_source_folder_status_labels()
        self._append_log(message, level=MessageLevel.WARNING)
        self._view_model.apply_cancelled(message)
        self._flush_pending_ui_updates()
        self._refresh_all_validation()

    def _on_worker_failed(self, message: str) -> None:
        self._logger.error("Worker failed: %s", message)
        self._pending_copy_event = None
        self._pending_delete_event = None
        self._pending_scan_event = None
        if self._active_operation_kind == "selected-folder-copy":
            for folder in self._selected_source_folders():
                folder_key = self._source_folder_key(folder)
                if self._folder_copy_statuses.get(folder_key) in {None, FolderCopyStatus.PENDING, FolderCopyStatus.RUNNING}:
                    self._folder_copy_statuses[folder_key] = FolderCopyStatus.FAILED
            self._refresh_source_folder_status_labels()
        self._append_log(message, level=MessageLevel.ERROR)
        status = JobStatus.SCAN_FAILED if self._active_operation_kind == "scan" else JobStatus.FAILED
        self._view_model.apply_failed(status, message)
        self._flush_pending_ui_updates()
        self._refresh_all_validation()
        self._show_message(
            title=(
                "Scan Failed"
                if self._active_operation_kind == "scan"
                else "Delete Failed"
                if self._active_operation_kind == "delete"
                else "Copy Failed"
            ),
            text=message,
            icon=QMessageBox.Icon.Critical,
        )

    def _on_worker_thread_finished(self) -> None:
        self._worker = None
        self._worker_thread = None
        self._active_operation_kind = None

    def _render_state(self) -> None:
        state = self._view_model.state
        self._apply_feedback_style(self.source_feedback_label, state.source_feedback, self._latest_validation.source.is_valid)
        self._apply_feedback_style(
            self.destination_feedback_label,
            state.destination_feedback,
            self._latest_validation.destination.is_valid,
        )
        self._apply_feedback_style(
            self.delete_target_feedback_label,
            self._latest_delete_validation.target.message,
            self._latest_delete_validation.target.is_valid,
        )
        self.source_details_label.setText(self._format_folder_details("source"))
        self.destination_details_label.setText(self._format_folder_details("destination"))
        self.delete_target_details_label.setText(self._format_folder_details("delete"))

        self.status_badge.setText(state.status.value)
        self._set_badge_tone(state.status_level)
        status_message = state.status_message
        if state.status == JobStatus.IDLE and not state.is_busy:
            if self._is_delete_tab():
                status_message = (
                    "Ready to delete the selected path."
                    if self._latest_delete_validation.can_start
                    else "Select a file or folder to delete."
                )
            else:
                status_message = (
                    "Ready for the selected file operation."
                    if self._latest_validation.can_start
                    else "Select a valid source and destination folder."
                )
        self.status_message_label.setText(status_message)
        self.current_log_label.setText(state.current_log_path)
        self.progress_label.setText(state.progress_message)
        self.progress_summary_label.setText(self._format_progress_summary())
        self.file_progress_caption_label.setText(
            "Current Path"
            if self._is_delete_context()
            else "Current Folder File"
            if self._active_operation_kind == "selected-folder-copy"
            else "Current File"
        )
        self.folder_progress_caption_label.setText(
            "Current Folder"
            if self._active_operation_kind != "selected-folder-copy"
            else "Current Selected Folder"
        )
        self.current_folder_label.setText(f"Folder: {state.current_folder}")
        self.current_item_label.setText(f"{'Path' if self._is_delete_context() else 'File'}: {state.current_item}")
        self.file_progress_label.setText(self._format_file_progress())
        self.folder_progress_label.setText(self._format_folder_progress())
        self.progress_stats_label.setText(self._format_progress_stats())

        if state.is_busy and state.last_percent is None:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            if state.last_percent is not None:
                self.progress_bar.setValue(state.last_percent)
            elif state.status in {JobStatus.COMPLETED, JobStatus.SCAN_COMPLETED}:
                self.progress_bar.setValue(100)
            else:
                self.progress_bar.setValue(0)
        self._set_progress_bar_value(self.file_progress_bar, state.file_percent)
        self._set_progress_bar_value(self.folder_progress_bar, state.folder_percent)

        is_busy = state.is_busy
        is_delete_tab = self._is_delete_tab()
        is_copy_tab = not is_delete_tab
        selected_mode = self._selected_operation_mode()
        is_direct_mode = is_copy_tab and selected_mode == OperationMode.DIRECT_COPY
        is_selected_folders_mode = is_copy_tab and selected_mode == OperationMode.SELECTED_FOLDERS
        is_duplicate_mode = is_copy_tab and selected_mode == OperationMode.DUPLICATE_AWARE
        has_scan_results = is_copy_tab and self._scan_result is not None and self._results_model.has_results()
        can_copy_validate = self._latest_validation.can_start and not is_busy
        can_delete_validate = self._latest_delete_validation.can_start and not is_busy
        selected_folder_count = len(self._selected_source_folders())
        has_loaded_source_folders = bool(self._source_child_folders)

        self.direct_actions_widget.setVisible(is_copy_tab and is_direct_mode)
        self.selected_folder_actions_widget.setVisible(is_copy_tab and is_selected_folders_mode)
        self.duplicate_actions_widget.setVisible(is_copy_tab and is_duplicate_mode)
        self.delete_actions_widget.setVisible(is_delete_tab)
        self.selected_folders_card.setVisible(is_copy_tab and is_selected_folders_mode)
        self.summary_card.setVisible(is_copy_tab and is_duplicate_mode)
        self.results_card.setVisible(is_copy_tab and is_duplicate_mode)
        self.detection_mode_label.setVisible(is_copy_tab and is_duplicate_mode)
        self.detection_mode_combo.setVisible(is_copy_tab and is_duplicate_mode)
        self.overwrite_policy_label.setVisible(is_copy_tab and is_duplicate_mode)
        self.overwrite_policy_combo.setVisible(is_copy_tab and is_duplicate_mode)
        self.detection_mode_combo.setEnabled(is_copy_tab and is_duplicate_mode and not is_busy)
        self.overwrite_policy_combo.setEnabled(is_copy_tab and is_duplicate_mode and not is_busy)
        self.parallel_copy_checkbox.setVisible(is_copy_tab and is_direct_mode)
        self.parallel_workers_label.setVisible(is_copy_tab and is_direct_mode)
        self.parallel_workers_spin.setVisible(is_copy_tab and is_direct_mode)
        self.parallel_copy_checkbox.setEnabled(is_copy_tab and is_direct_mode and not is_busy)
        self.parallel_workers_spin.setEnabled(
            is_copy_tab and is_direct_mode and not is_busy and self.parallel_copy_checkbox.isChecked()
        )
        self.parallel_delete_checkbox.setEnabled(is_delete_tab and not is_busy)
        self.parallel_delete_workers_label.setVisible(is_delete_tab)
        self.parallel_delete_workers_spin.setVisible(is_delete_tab)
        self.parallel_delete_workers_spin.setEnabled(
            is_delete_tab and not is_busy and self.parallel_delete_checkbox.isChecked()
        )
        self.delete_root_checkbox.setEnabled(
            is_delete_tab and not is_busy and self._latest_delete_validation.is_directory
        )

        self.source_input.setEnabled(not is_busy)
        self.destination_input.setEnabled(not is_busy)
        self.source_browse_button.setEnabled(not is_busy)
        self.destination_browse_button.setEnabled(not is_busy)
        self.delete_target_input.setEnabled(not is_busy)
        self.delete_browse_folder_button.setEnabled(not is_busy)
        self.delete_browse_file_button.setEnabled(not is_busy)

        self.start_button.setEnabled(is_copy_tab and is_direct_mode and can_copy_validate)
        self.copy_selected_folders_button.setEnabled(
            is_copy_tab
            and is_selected_folders_mode
            and not is_busy
            and self._latest_validation.source.is_valid
            and self._latest_validation.destination.is_valid
            and self._latest_validation.destination_exists
            and selected_folder_count > 0
        )
        self.delete_button.setEnabled(is_delete_tab and can_delete_validate)
        self.scan_button.setEnabled(is_copy_tab and is_duplicate_mode and can_copy_validate)
        self.copy_selected_button.setEnabled(
            is_copy_tab and is_duplicate_mode and (not is_busy) and has_scan_results and self._results_model.selected_count() > 0
        )
        self.select_all_folders_button.setEnabled(is_copy_tab and is_selected_folders_mode and has_loaded_source_folders and not is_busy)
        self.deselect_all_folders_button.setEnabled(is_copy_tab and is_selected_folders_mode and has_loaded_source_folders and not is_busy)
        self.refresh_folders_button.setEnabled(is_copy_tab and is_selected_folders_mode and self._latest_validation.source.is_valid and not is_busy)
        self.source_folders_tree.setEnabled(is_copy_tab and is_selected_folders_mode and has_loaded_source_folders and not is_busy)
        self.select_non_duplicates_button.setEnabled(is_copy_tab and is_duplicate_mode and has_scan_results and not is_busy)
        self.deselect_all_button.setEnabled(is_copy_tab and is_duplicate_mode and has_scan_results and not is_busy)
        self.filter_combo.setEnabled(is_copy_tab and is_duplicate_mode and has_scan_results and not is_busy)
        self.cancel_button.setEnabled(is_busy and self._worker is not None)
        self.selected_folders_state_label.setVisible(
            self._source_child_folder_loading or not self._source_child_folders or self._source_child_folder_error is not None
        )
        self.source_folders_tree.setVisible(bool(self._source_child_folders))
        self.selected_folders_state_label.setText(self._selected_folders_state_text())
        self.selected_folders_summary_label.setText(self._selected_folders_summary_text())

    def _set_mode(self, mode: OperationMode) -> None:
        index = self.operation_mode_combo.findData(mode)
        if index >= 0 and self.operation_mode_combo.currentIndex() != index:
            self.operation_mode_combo.setCurrentIndex(index)

    def _update_summary(self, scan_result: ScanResult) -> None:
        summary = scan_result.summary
        self.summary_labels["source"].setText(str(summary.total_source_files))
        self.summary_labels["destination"].setText(str(summary.total_destination_files))
        self.summary_labels["non_duplicate"].setText(str(summary.non_duplicate_count))
        self.summary_labels["duplicate"].setText(str(summary.duplicate_count))
        self.summary_labels["conflict"].setText(str(summary.conflict_count))
        self.summary_labels["unreadable"].setText(str(summary.unreadable_count))
        self.summary_labels["skipped"].setText(str(summary.skipped_count))
        self.summary_labels["elapsed"].setText(f"{summary.elapsed_time:.2f}s")

    def _reset_summary(self) -> None:
        for label in self.summary_labels.values():
            label.setText("-")

    def _invalidate_scan_result_if_stale(self, *, force: bool = False) -> None:
        if self._scan_result is None:
            return
        current_context = self._current_scan_context()
        if force or self._scan_context != current_context:
            self._invalidate_scan_result(force=True)

    def _invalidate_scan_result(self, *, force: bool) -> None:
        if self._scan_result is None and not force:
            return
        self._scan_result = None
        self._scan_context = None
        self._results_model.clear()
        self._reset_summary()

    def _current_scan_context(self) -> tuple[str, str, DuplicateDetectionMode]:
        return (
            self.source_input.text().strip(),
            self.destination_input.text().strip(),
            self._selected_detection_mode(),
        )

    def _current_copy_profile(self) -> CopyProfile:
        return CopyProfile(
            direct_copy_engine=(
                DirectCopyEngine.PARALLEL_FOLDER_COPY
                if self.parallel_copy_checkbox.isChecked()
                else DirectCopyEngine.ROBOCOPY
            ),
            parallel_copy_workers=self.parallel_workers_spin.value(),
        )

    def _current_delete_profile(self) -> DeleteProfile:
        return DeleteProfile(
            parallel_enabled=self.parallel_delete_checkbox.isChecked(),
            parallel_workers=self.parallel_delete_workers_spin.value(),
            delete_root=self.delete_root_checkbox.isChecked(),
        )

    def _selected_operation_mode(self) -> OperationMode:
        return self.operation_mode_combo.currentData() or OperationMode.DIRECT_COPY

    def _selected_detection_mode(self) -> DuplicateDetectionMode:
        return self.detection_mode_combo.currentData() or DuplicateDetectionMode.PATH_AWARE

    def _selected_overwrite_policy(self) -> OverwritePolicy:
        return self.overwrite_policy_combo.currentData() or OverwritePolicy.SKIP

    def _is_delete_tab(self) -> bool:
        return self.workflow_tabs.currentWidget() is self.delete_tab

    def _is_delete_context(self) -> bool:
        return self._is_delete_tab() or self._active_operation_kind == "delete"

    def _format_folder_details(self, role: str) -> str:
        if role == "delete":
            if self._latest_delete_validation.is_file:
                size_text = (
                    self._format_bytes(self._latest_delete_validation.target_size)
                    if self._latest_delete_validation.target_size is not None
                    else "Unknown size"
                )
                return f"Selected file | {size_text}"
            details = self._delete_folder_details
        else:
            details = self._source_folder_details if role == "source" else self._destination_folder_details
        if details is not None:
            unreadable = (
                f" | {details.unreadable_entries} unreadable entries"
                if details.unreadable_entries
                else ""
            )
            size_on_disk = (
                f" | on disk {self._format_bytes(details.estimated_size_on_disk)}"
                if details.estimated_size_on_disk is not None
                else ""
            )
            allocation_unit = (
                f" | allocation unit {self._format_bytes(details.allocation_unit_size)}"
                if details.allocation_unit_size is not None
                and details.allocation_unit_size >= self._LARGE_ALLOCATION_UNIT_BYTES
                else ""
            )
            return (
                f"{details.file_count} files | {details.folder_count} folders | "
                f"{self._format_bytes(details.total_size)}{size_on_disk}{allocation_unit}{unreadable}"
            )
        if role == "source":
            if self._folder_detail_threads["source"] is not None:
                return "Loading source folder details..."
            return "Folder details will appear after you select an existing source folder."
        if role == "delete":
            if self._folder_detail_threads["delete"] is not None:
                return "Loading delete target details..."
            return "Delete details will appear after you select an existing file or folder."
        if self._latest_validation.destination.is_valid and not self._latest_validation.destination_exists:
            return "Destination folder does not exist yet. Details will appear after it is created."
        if self._folder_detail_threads["destination"] is not None:
            return "Loading destination folder details..."
        return "Folder details will appear after you select an existing destination folder."

    def _format_progress_summary(self) -> str:
        state = self._view_model.state
        percent = f"{state.last_percent}%" if state.last_percent is not None else "Working..."
        item_label, folder_label = self._progress_terms()
        file_counts = self._format_count_pair(state.processed_files, state.total_files, item_label)
        folder_counts = self._format_count_pair(state.processed_folders, state.total_folders, folder_label)
        if self._active_operation_kind == "selected-folder-copy" and state.bytes_total is None and state.bytes_processed == 0:
            bytes_text = "Robocopy-managed"
        else:
            bytes_text = (
                f"{self._format_bytes(state.bytes_processed)} / {self._format_bytes(state.bytes_total)}"
                if state.bytes_total is not None
                else self._format_bytes(state.bytes_processed)
            )
        return f"{percent} | {file_counts} | {folder_counts} | {bytes_text}"

    def _format_file_progress(self) -> str:
        state = self._view_model.state
        if self._active_operation_kind == "selected-folder-copy":
            if state.file_percent is not None:
                return f"{state.file_percent}%"
            if state.current_item != "No file activity yet.":
                return state.current_item
            return "Waiting for robocopy file output."
        if state.item_bytes_total is not None:
            percent = f"{state.file_percent}%" if state.file_percent is not None else "Working..."
            return (
                f"{percent} | {self._format_bytes(state.item_bytes_processed)} / "
                f"{self._format_bytes(state.item_bytes_total)}"
            )
        return "No delete activity yet." if self._is_delete_context() else "No file activity yet."

    def _format_folder_progress(self) -> str:
        state = self._view_model.state
        if self._active_operation_kind == "selected-folder-copy":
            if state.folder_percent is not None:
                return f"{state.folder_percent}%"
            if state.current_folder != "No folder activity yet.":
                return state.current_folder
            return "Waiting for the next selected folder."
        if state.folder_bytes_total is not None:
            percent = f"{state.folder_percent}%" if state.folder_percent is not None else "Working..."
            return (
                f"{percent} | {self._format_bytes(state.folder_bytes_processed)} / "
                f"{self._format_bytes(state.folder_bytes_total)}"
            )
        return "No folder activity yet."

    def _format_progress_stats(self) -> str:
        state = self._view_model.state
        item_label, folder_label = self._progress_terms()
        return (
            f"{item_label.capitalize()} processed: {self._format_count_pair(state.processed_files, state.total_files, '')} | "
            f"{folder_label.capitalize()}: {self._format_count_pair(state.processed_folders, state.total_folders, '')}"
        )

    def _progress_terms(self) -> tuple[str, str]:
        if self._is_delete_context():
            return ("items", "folders")
        if self._active_operation_kind == "selected-folder-copy" or self._selected_operation_mode() == OperationMode.SELECTED_FOLDERS:
            return ("folders", "completed folders")
        return ("files", "folder groups")

    @staticmethod
    def _format_count_pair(processed: int, total: int | None, label: str) -> str:
        base = f"{processed}/{total}" if total is not None else str(processed)
        return f"{base} {label}".strip()

    @staticmethod
    def _format_bytes(value: int | None) -> str:
        if value is None:
            return "Unknown size"
        if value < 1024:
            return f"{value} B"
        units = ["KB", "MB", "GB", "TB"]
        size = float(value)
        unit = "B"
        for unit in units:
            size /= 1024.0
            if size < 1024.0:
                return f"{size:.1f} {unit}"
        return f"{size:.1f} PB"

    def _destination_has_large_allocation_unit(self) -> bool:
        allocation_unit_size = self._destination_allocation_unit_size()
        return (
            allocation_unit_size is not None
            and allocation_unit_size >= self._LARGE_ALLOCATION_UNIT_BYTES
            and self._source_has_many_files()
        )

    def _destination_allocation_unit_size(self) -> int | None:
        destination = self._latest_validation.normalized_destination or Path(self.destination_input.text())
        try:
            return self._inspect_folder.allocation_unit_size(str(destination))
        except Exception as exc:
            self._logger.debug("Could not read destination allocation unit for %s: %s", destination, exc)
            return None

    def _source_has_many_files(self) -> bool:
        return self._source_folder_details is None or self._source_folder_details.file_count >= 100

    def _large_allocation_unit_warning_text(self) -> str:
        allocation_unit_size = self._destination_allocation_unit_size()
        allocation_text = self._format_bytes(allocation_unit_size)
        detail_text = (
            "The destination volume uses large allocation units, so each small file can consume at least "
            f"{allocation_text} on disk."
        )
        if self._source_folder_details is not None and allocation_unit_size is not None:
            small_file_upper_bound = self._source_folder_details.file_count * allocation_unit_size
            detail_text += (
                f"\n\nThis source has {self._source_folder_details.file_count:,} files. "
                f"For many small files, Windows folder Properties can report close to "
                f"{self._format_bytes(small_file_upper_bound)} as Size on disk even when file content is only "
                f"{self._format_bytes(self._source_folder_details.total_size)}."
            )
        detail_text += "\n\nContinue with the copy anyway?"
        return detail_text

    @staticmethod
    def _set_progress_bar_value(progress_bar: QProgressBar, percent: int | None) -> None:
        if percent is None:
            progress_bar.setRange(0, 100)
            progress_bar.setValue(0)
            return
        progress_bar.setRange(0, 100)
        progress_bar.setValue(percent)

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
        if len(self._pending_log_lines) >= self._MAX_PENDING_LOG_LINES:
            self._pending_log_lines.popleft()
            self._dropped_log_line_count += 1
        self._pending_log_lines.append((line, level))
        self._schedule_ui_flush()

    def _schedule_ui_flush(self) -> None:
        self._pending_render = True
        if not self._ui_flush_timer.isActive():
            self._ui_flush_timer.start()

    def _flush_pending_ui_updates(self) -> None:
        if self._pending_scan_event is not None:
            self._view_model.apply_scan_event(self._pending_scan_event)
            self._pending_scan_event = None
        elif self._pending_copy_event is not None:
            self._view_model.apply_copy_event(self._pending_copy_event)
            self._pending_copy_event = None
        elif self._pending_delete_event is not None:
            self._view_model.apply_delete_event(self._pending_delete_event)
            self._pending_delete_event = None

        lines_to_write: list[str] = []
        if self._dropped_log_line_count:
            lines_to_write.append(
                f"[{datetime.now().strftime('%H:%M:%S')}] [WARNING] "
                f"Live log skipped {self._dropped_log_line_count} updates while the UI was busy. "
                "Full robocopy output remains in the job log file."
            )
            self._dropped_log_line_count = 0

        if self._pending_log_lines:
            formatted_lines = []
            while self._pending_log_lines and len(formatted_lines) < self._MAX_LOG_LINES_PER_FLUSH:
                line, level = self._pending_log_lines.popleft()
                timestamp = datetime.now().strftime("%H:%M:%S")
                prefix = level.value.upper()
                formatted_lines.append(f"[{timestamp}] [{prefix}] {line}")
            lines_to_write.extend(formatted_lines)

        if lines_to_write:
            self.log_view.appendPlainText("\n".join(lines_to_write))
            scrollbar = self.log_view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())
        if self._pending_render:
            self._pending_render = False
            self._render_state()
        if (
            self._pending_log_lines
            or self._pending_copy_event is not None
            or self._pending_delete_event is not None
            or self._pending_scan_event is not None
        ):
            self._schedule_ui_flush()

    def _reset_pending_ui_state(self) -> None:
        self._pending_log_lines.clear()
        self._pending_copy_event = None
        self._pending_delete_event = None
        self._pending_scan_event = None
        self._dropped_log_line_count = 0
        self._pending_render = False
        self._ui_flush_timer.stop()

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
                "Operation Still Running",
                "A file operation is still running. Cancel it and keep the window open until the process stops?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if choice == QMessageBox.StandardButton.Yes:
                self._cancel_active_operation()
            event.ignore()
            return
        super().closeEvent(event)
