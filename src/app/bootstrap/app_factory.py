"""Composition root for the desktop application."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QApplication

from app.application.use_cases.cancel_copy_job import CancelCopyJobUseCase
from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.application.use_cases.validate_copy_paths import ValidateCopyPathsUseCase
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.log_paths import LogPathStrategy
from app.infrastructure.robocopy.command_builder import RobocopyCommandBuilder
from app.infrastructure.robocopy.executor import RobocopyExecutor
from app.infrastructure.robocopy.output_parser import RobocopyOutputParser
from app.presentation.styles.theme import apply_dark_theme
from app.presentation.windows.main_window import MainWindow

from .logging_config import configure_logging


def build_application() -> tuple[QApplication, MainWindow]:
    """Build the QApplication and the main window with all runtime dependencies."""
    qt_app = QApplication([])
    qt_app.setApplicationName("Robocopy Orchestrator")
    qt_app.setOrganizationName("Robocopy Orchestrator")
    apply_dark_theme(qt_app)

    base_path = Path.cwd()
    log_paths = LogPathStrategy(base_path / "logs")
    log_paths.ensure_directories()
    logger = configure_logging(log_paths)

    filesystem = LocalFileSystem()
    validator = ValidateCopyPathsUseCase(filesystem)
    parser = RobocopyOutputParser()
    command_builder = RobocopyCommandBuilder()
    executor = RobocopyExecutor(command_builder, parser, filesystem, logger)

    start_copy_job = StartCopyJobUseCase(
        validator=validator,
        engine=executor,
        filesystem=filesystem,
        log_paths=log_paths,
        logger=logger,
    )
    cancel_copy_job = CancelCopyJobUseCase(executor=executor, logger=logger)

    window = MainWindow(
        validator=validator,
        start_copy_job=start_copy_job,
        cancel_copy_job=cancel_copy_job,
        logger=logger,
    )
    return qt_app, window
