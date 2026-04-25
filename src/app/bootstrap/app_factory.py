"""Composition root for the desktop application."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QApplication

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.use_cases.build_copy_plan import BuildCopyPlanUseCase
from app.application.use_cases.build_selected_folder_copy_plan import BuildSelectedFolderCopyPlanUseCase
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.execute_selective_copy import ExecuteSelectiveCopyUseCase
from app.application.use_cases.execute_selected_folder_copy import ExecuteSelectedFolderCopyUseCase
from app.application.use_cases.inspect_folder import InspectFolderUseCase
from app.application.use_cases.load_source_child_folders import LoadSourceChildFoldersUseCase
from app.application.use_cases.scan_for_duplicates import ScanForDuplicatesUseCase
from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.application.use_cases.start_delete_job import StartDeleteJobUseCase
from app.application.use_cases.validate_delete_target import ValidateDeleteTargetUseCase
from app.application.use_cases.validate_paths import ValidatePathsUseCase
from app.infrastructure.duplicates.scanner import DuplicateScanner
from app.infrastructure.filesystem.adaptive_copy_engine import AdaptiveCopyEngine
from app.infrastructure.filesystem.folder_discovery import FileSystemFolderDiscoveryService
from app.infrastructure.filesystem.folder_inspector import FolderInspector
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.filesystem.parallel_copy_engine import ParallelFolderCopyEngine
from app.infrastructure.filesystem.parallel_delete_engine import ParallelDeleteEngine
from app.infrastructure.filesystem.selective_copy_service import BufferedSelectiveCopyService
from app.infrastructure.hashing.content_hasher import ContentHasher
from app.infrastructure.logging.log_paths import LogPathStrategy
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.robocopy.command_builder import RobocopyCommandBuilder
from app.infrastructure.robocopy.executor import RobocopyExecutor
from app.infrastructure.robocopy.folder_copy_executor import RobocopyFolderCopyExecutor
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
    validator = ValidatePathsUseCase(filesystem)
    delete_validator = ValidateDeleteTargetUseCase(filesystem, protected_paths=(base_path,))
    inspect_folder = InspectFolderUseCase(filesystem=filesystem, inspector=FolderInspector(filesystem))
    load_source_child_folders = LoadSourceChildFoldersUseCase(
        filesystem=filesystem,
        discovery_service=FileSystemFolderDiscoveryService(filesystem),
    )
    active_operations = ActiveOperationRegistry()
    operation_log_writer = OperationLogWriter(filesystem)

    parser = RobocopyOutputParser()
    command_builder = RobocopyCommandBuilder()
    robocopy_executor = RobocopyExecutor(command_builder, parser, filesystem, logger)
    selected_folder_executor = RobocopyFolderCopyExecutor(
        command_builder=command_builder,
        output_parser=parser,
        filesystem=filesystem,
        log_writer=operation_log_writer,
        logger=logger,
    )
    parallel_copy_executor = ParallelFolderCopyEngine(filesystem, operation_log_writer, logger)
    parallel_delete_engine = ParallelDeleteEngine(filesystem, operation_log_writer, logger)
    direct_copy_engine = AdaptiveCopyEngine(robocopy_engine=robocopy_executor, parallel_engine=parallel_copy_executor)
    start_copy_job = StartCopyJobUseCase(
        validator=validator,
        engine=direct_copy_engine,
        filesystem=filesystem,
        log_paths=log_paths,
        logger=logger,
        active_operations=active_operations,
    )
    start_delete_job = StartDeleteJobUseCase(
        validator=delete_validator,
        engine=parallel_delete_engine,
        log_paths=log_paths,
        logger=logger,
        active_operations=active_operations,
    )

    duplicate_scanner = DuplicateScanner(
        filesystem=filesystem,
        hasher=ContentHasher(filesystem),
        log_writer=operation_log_writer,
    )
    scan_for_duplicates = ScanForDuplicatesUseCase(
        validator=validator,
        scanner=duplicate_scanner,
        active_operations=active_operations,
        log_paths=log_paths,
        logger=logger,
    )

    build_copy_plan = BuildCopyPlanUseCase(filesystem)
    build_selected_folder_copy_plan = BuildSelectedFolderCopyPlanUseCase(filesystem)
    selective_copy_service = BufferedSelectiveCopyService(filesystem, operation_log_writer)
    execute_selective_copy = ExecuteSelectiveCopyUseCase(
        build_copy_plan=build_copy_plan,
        executor=selective_copy_service,
        active_operations=active_operations,
        log_paths=log_paths,
        logger=logger,
    )
    execute_selected_folder_copy = ExecuteSelectedFolderCopyUseCase(
        validator=validator,
        build_copy_plan=build_selected_folder_copy_plan,
        executor=selected_folder_executor,
        active_operations=active_operations,
        log_paths=log_paths,
        logger=logger,
    )
    cancel_active_operation = CancelActiveOperationUseCase(active_operations=active_operations, logger=logger)

    window = MainWindow(
        validator=validator,
        delete_validator=delete_validator,
        inspect_folder=inspect_folder,
        load_source_child_folders=load_source_child_folders,
        start_copy_job=start_copy_job,
        start_delete_job=start_delete_job,
        scan_for_duplicates=scan_for_duplicates,
        execute_selective_copy=execute_selective_copy,
        execute_selected_folder_copy=execute_selected_folder_copy,
        cancel_active_operation=cancel_active_operation,
        logger=logger,
    )
    return qt_app, window
