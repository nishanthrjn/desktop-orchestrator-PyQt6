"""Project Structure Generator tab."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (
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
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.application.services.project_structure_parser import ProjectStructureParseError, ProjectStructureParser
from app.application.services.project_structure_validator import ProjectStructureValidator
from app.domain.project_structure_models import ProjectStructureCreationResult, ProjectTemplate
from app.infrastructure.project_structure.service import ProjectStructureService
from app.presentation.workers.project_structure_worker import ProjectStructureCreationWorker


class ProjectStructureGeneratorWidget(QWidget):
    """Reusable widget for creating project folder/file structures from YAML templates."""

    busy_changed = pyqtSignal(bool)

    def __init__(
        self,
        parser: ProjectStructureParser,
        validator: ProjectStructureValidator,
        service: ProjectStructureService,
        *,
        templates_directory: Path | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        super().__init__()
        self._parser = parser
        self._validator = validator
        self._service = service
        self._templates_directory = templates_directory
        self._logger = logger or logging.getLogger(__name__)
        self._current_template: ProjectTemplate | None = None
        self._current_project_root: Path | None = None
        self._worker_thread: QThread | None = None
        self._worker: ProjectStructureCreationWorker | None = None

        self._build_ui()
        self._connect_signals()
        self._load_template_choices()
        self._render_idle()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        config_card = QFrame()
        config_card.setObjectName("card")
        config_layout = QGridLayout(config_card)
        config_layout.setContentsMargins(20, 20, 20, 20)
        config_layout.setHorizontalSpacing(12)
        config_layout.setVerticalSpacing(10)

        target_label = QLabel("&Target Directory")
        target_label.setObjectName("sectionLabel")
        self.target_input = QLineEdit()
        self.target_input.setPlaceholderText(r"Example: C:\Work\Projects")
        self.target_browse_button = QPushButton("Browse Target")
        target_label.setBuddy(self.target_input)

        template_label = QLabel("&YAML Template")
        template_label.setObjectName("sectionLabel")
        self.template_input = QLineEdit()
        self.template_input.setPlaceholderText(r"Example: C:\Templates\python-research-project.yaml")
        self.template_browse_button = QPushButton("Browse Template")
        template_label.setBuddy(self.template_input)

        sample_label = QLabel("Sample Template")
        sample_label.setObjectName("sectionLabel")
        self.sample_template_combo = QComboBox()
        self.sample_template_combo.addItem("Select sample...", "")

        self.validation_label = QLabel("Choose a target directory and YAML template.")
        self.validation_label.setObjectName("feedbackLabel")
        self.validation_label.setWordWrap(True)

        config_layout.addWidget(target_label, 0, 0)
        config_layout.addWidget(self.target_input, 1, 0, 1, 2)
        config_layout.addWidget(self.target_browse_button, 1, 2)
        config_layout.addWidget(template_label, 2, 0)
        config_layout.addWidget(self.template_input, 3, 0, 1, 2)
        config_layout.addWidget(self.template_browse_button, 3, 2)
        config_layout.addWidget(sample_label, 4, 0)
        config_layout.addWidget(self.sample_template_combo, 5, 0, 1, 3)
        config_layout.addWidget(self.validation_label, 6, 0, 1, 3)
        config_layout.setColumnStretch(0, 2)
        config_layout.setColumnStretch(1, 2)
        config_layout.setColumnStretch(2, 1)
        layout.addWidget(config_card)

        actions_card = QFrame()
        actions_card.setObjectName("card")
        actions_layout = QHBoxLayout(actions_card)
        actions_layout.setContentsMargins(18, 14, 18, 14)
        actions_layout.setSpacing(12)
        self.validate_button = QPushButton("Validate")
        self.create_button = QPushButton("Create Project Structure")
        self.create_button.setProperty("variant", "primary")
        self.open_button = QPushButton("Open Created Project")
        actions_layout.addWidget(self.validate_button)
        actions_layout.addWidget(self.create_button)
        actions_layout.addWidget(self.open_button)
        actions_layout.addStretch(1)
        layout.addWidget(actions_card)

        preview_card = QFrame()
        preview_card.setObjectName("card")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(18, 18, 18, 18)
        preview_layout.setSpacing(12)
        preview_header = QLabel("Structure Preview")
        preview_header.setObjectName("sectionLabel")
        self.preview_tree = QTreeWidget()
        self.preview_tree.setHeaderLabels(["Name", "Type"])
        self.preview_tree.setMinimumHeight(280)
        self.preview_tree.setAlternatingRowColors(True)
        self.preview_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.preview_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        preview_layout.addWidget(preview_header)
        preview_layout.addWidget(self.preview_tree)
        layout.addWidget(preview_card, stretch=1)

        status_card = QFrame()
        status_card.setObjectName("card")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(18, 18, 18, 18)
        status_layout.setSpacing(12)
        status_header = QLabel("Generator Status")
        status_header.setObjectName("sectionLabel")
        self.status_output = QPlainTextEdit()
        self.status_output.setReadOnly(True)
        self.status_output.setUndoRedoEnabled(False)
        self.status_output.document().setMaximumBlockCount(2000)
        self.status_output.setMinimumHeight(150)
        status_layout.addWidget(status_header)
        status_layout.addWidget(self.status_output)
        layout.addWidget(status_card, stretch=1)

    def _connect_signals(self) -> None:
        self.target_browse_button.clicked.connect(self._browse_target_directory)
        self.template_browse_button.clicked.connect(self._browse_template)
        self.sample_template_combo.currentIndexChanged.connect(self._on_sample_template_selected)
        self.template_input.textChanged.connect(self._on_template_path_changed)
        self.validate_button.clicked.connect(lambda: self._validate_and_preview(show_success=True))
        self.create_button.clicked.connect(self._create_project_structure)
        self.open_button.clicked.connect(self._open_created_project)

    def _load_template_choices(self) -> None:
        if self._templates_directory is None or not self._templates_directory.exists():
            return
        for path in sorted(self._templates_directory.glob("*.y*ml")):
            self.sample_template_combo.addItem(path.name, str(path))

    def _browse_target_directory(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Select Target Directory", self.target_input.text() or "")
        if directory:
            self.target_input.setText(directory)

    def _browse_template(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select YAML Template",
            self.template_input.text() or "",
            "YAML templates (*.yaml *.yml)",
        )
        if file_path:
            self.template_input.setText(file_path)

    def _on_sample_template_selected(self) -> None:
        template_path = self.sample_template_combo.currentData()
        if template_path:
            self.template_input.setText(str(template_path))

    def _on_template_path_changed(self) -> None:
        self._current_template = None
        self._current_project_root = None
        self.open_button.setEnabled(False)
        if self.template_input.text().strip():
            self._validate_and_preview(show_success=False)
        else:
            self.preview_tree.clear()
            self._set_validation_message("Choose a YAML template.", False)
            self.create_button.setEnabled(False)

    def _validate_and_preview(self, *, show_success: bool) -> ProjectTemplate | None:
        self.preview_tree.clear()
        template_path_text = self.template_input.text().strip()
        if not template_path_text:
            self._set_validation_message("Select a YAML template file.", False)
            self.create_button.setEnabled(False)
            return None

        try:
            template = self._parser.parse_file(Path(template_path_text))
        except ProjectStructureParseError as exc:
            self._logger.warning("Project structure template parse failed: %s", exc)
            self._current_template = None
            self._set_validation_message(str(exc), False)
            self._write_status(f"Validation failed: {exc}")
            self.create_button.setEnabled(False)
            return None

        validation = self._validator.validate(template)
        if not validation.is_valid:
            self._current_template = None
            self._set_validation_message(validation.message_text, False)
            self._write_status("Validation failed:\n" + validation.message_text)
            self.create_button.setEnabled(False)
            return None

        self._current_template = template
        self._populate_preview(template)
        message = f"Template is valid. Project root will be: {self._project_root_preview(template)}"
        self._set_validation_message(message, True)
        if show_success:
            self._write_status(message)
        self.create_button.setEnabled(True)
        return template

    def _create_project_structure(self) -> None:
        target_text = self.target_input.text().strip()
        if not target_text:
            self._set_validation_message("Select a target directory before creating the project.", False)
            return

        target_directory = Path(target_text)
        if not target_directory.exists() or not target_directory.is_dir():
            self._set_validation_message("Target directory must exist and must be a folder.", False)
            return

        template = self._validate_and_preview(show_success=False)
        if template is None:
            return

        self._logger.info("Selected target directory: %s", target_directory)
        self._logger.info("Selected template path: %s", template.source_path)
        self._write_status(f"Creating project structure at {target_directory / template.name}...")
        self._set_busy(True)

        self._worker_thread = QThread(self)
        self._worker = ProjectStructureCreationWorker(self._service, target_directory, template)
        self._worker.moveToThread(self._worker_thread)
        self._worker_thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_creation_finished)
        self._worker.failed.connect(self._on_creation_failed)
        self._worker.finished.connect(self._worker_thread.quit)
        self._worker.failed.connect(self._worker_thread.quit)
        self._worker_thread.finished.connect(self._cleanup_worker)
        self._worker_thread.start()

    def _on_creation_finished(self, result: object) -> None:
        if not isinstance(result, ProjectStructureCreationResult):
            self._on_creation_failed("Creation returned an unexpected result.")
            return
        self._current_project_root = result.project_root
        lines = [result.summary_text()]
        lines.extend(f"[{message.level.upper()}] {message.text}" for message in result.messages)
        self._write_status("\n".join(lines))
        self.open_button.setEnabled(result.project_root.exists())
        if result.succeeded:
            self._set_validation_message(result.summary_text(), True)
        else:
            self._set_validation_message(result.summary_text(), False)

    def _on_creation_failed(self, message: str) -> None:
        self._write_status(f"Creation failed: {message}")
        self._set_validation_message(f"Creation failed: {message}", False)
        self.open_button.setEnabled(False)

    def _cleanup_worker(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
        if self._worker_thread is not None:
            self._worker_thread.deleteLater()
        self._worker = None
        self._worker_thread = None
        self._set_busy(False)

    def _populate_preview(self, template: ProjectTemplate) -> None:
        root_item = QTreeWidgetItem([template.name, "folder"])
        root_item.setExpanded(True)
        self.preview_tree.addTopLevelItem(root_item)

        nodes: dict[str, QTreeWidgetItem] = {"": root_item}
        for structure_item in sorted(template.structure, key=lambda item: item.path.lower()):
            parts = [part for segment in structure_item.path.split("/") for part in segment.split("\\") if part]
            parent_key = ""
            parent_item = root_item
            for index, part in enumerate(parts):
                key = "/".join(parts[: index + 1]).lower()
                is_leaf = index == len(parts) - 1
                label_type = structure_item.item_type if is_leaf else "folder"
                child = nodes.get(key)
                if child is None:
                    child = QTreeWidgetItem([part, label_type])
                    child.setExpanded(True)
                    parent_item.addChild(child)
                    nodes[key] = child
                parent_key = key
                parent_item = child
            if parent_key:
                nodes[parent_key].setText(1, structure_item.item_type)

        self.preview_tree.expandAll()

    def _project_root_preview(self, template: ProjectTemplate) -> Path:
        target_text = self.target_input.text().strip()
        return Path(target_text) / template.name if target_text else Path(template.name)

    def _open_created_project(self) -> None:
        if self._current_project_root is None:
            return
        try:
            if os.name == "nt":
                os.startfile(self._current_project_root)  # type: ignore[attr-defined]
            else:
                QMessageBox.information(self, "Project Created", str(self._current_project_root))
        except OSError as exc:
            self._set_validation_message(f"Could not open project folder: {exc}", False)

    def _set_busy(self, is_busy: bool) -> None:
        self.busy_changed.emit(is_busy)
        self.target_input.setEnabled(not is_busy)
        self.target_browse_button.setEnabled(not is_busy)
        self.template_input.setEnabled(not is_busy)
        self.template_browse_button.setEnabled(not is_busy)
        self.sample_template_combo.setEnabled(not is_busy)
        self.validate_button.setEnabled(not is_busy)
        self.create_button.setEnabled(not is_busy and self._current_template is not None)

    def _render_idle(self) -> None:
        self.create_button.setEnabled(False)
        self.open_button.setEnabled(False)

    def _set_validation_message(self, message: str, is_valid: bool) -> None:
        self.validation_label.setText(message)
        self.validation_label.setStyleSheet(f"color: {'#8be0b4' if is_valid else '#f1b0b0'};")

    def _write_status(self, message: str) -> None:
        self.status_output.setPlainText(message)
