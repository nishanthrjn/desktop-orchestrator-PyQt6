"""Composition root for the desktop application."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.services.project_structure_parser import ProjectStructureParser
from app.application.services.project_structure_validator import ProjectStructureValidator
from app.application.services.pdf_export_file_naming import OutputPathPlanner
from app.application.services.pdf_export_service import PdfExportService
from app.application.services.pdf_intelligence_output_planner import PdfIntelligenceOutputPlanner
from app.application.services.pdf_intelligence_service import PdfIntelligenceService
from app.application.services.jupyter_notebook_analyzer import JupyterNotebookAnalyzer
from app.application.services.jupyter_output_planner import JupyterOutputPlanner
from app.application.services.jupyter_extraction_service import JupyterExtractionService
from app.application.use_cases.build_copy_plan import BuildCopyPlanUseCase
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.execute_selective_copy import ExecuteSelectiveCopyUseCase
from app.application.use_cases.inspect_folder import InspectFolderUseCase
from app.application.use_cases.scan_for_duplicates import ScanForDuplicatesUseCase
from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.application.use_cases.start_delete_job import StartDeleteJobUseCase
from app.application.use_cases.validate_delete_target import ValidateDeleteTargetUseCase
from app.application.use_cases.validate_paths import ValidatePathsUseCase
from app.application.use_cases.export_pdf_pages import ExportPdfPagesUseCase
from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.application.use_cases.run_pdf_intelligence import RunPdfIntelligenceUseCase
from app.application.use_cases.run_jupyter_extraction import RunJupyterExtractionUseCase
from app.infrastructure.duplicates.scanner import DuplicateScanner
from app.infrastructure.filesystem.adaptive_copy_engine import AdaptiveCopyEngine
from app.infrastructure.filesystem.folder_inspector import FolderInspector
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.filesystem.parallel_copy_engine import ParallelFolderCopyEngine
from app.infrastructure.filesystem.parallel_delete_engine import ParallelDeleteEngine
from app.infrastructure.filesystem.selective_copy_service import BufferedSelectiveCopyService
from app.infrastructure.hashing.content_hasher import ContentHasher
from app.infrastructure.logging.log_paths import LogPathStrategy
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.project_structure.service import ProjectStructureService
from app.infrastructure.robocopy.command_builder import RobocopyCommandBuilder
from app.infrastructure.robocopy.executor import RobocopyExecutor
from app.infrastructure.robocopy.output_parser import RobocopyOutputParser
from app.application.use_cases.convert_pdfs import ConvertPdfsUseCase
from app.application.use_cases.merge_markdowns import MergeMarkdownsUseCase
from app.infrastructure.pdf2md.converter import PdfConverter
from app.infrastructure.pdf2md.merger import MarkdownMerger
from app.infrastructure.pdf_export.page_image_writer import AtomicPngWriter
from app.infrastructure.pdf_export.page_image_stitcher import PageImageStitcher
from app.infrastructure.pdf_export.pdfium_renderer import PdfiumPageRenderer
from app.infrastructure.pdf_export.report_exporter import JsonPdfConversionReportExporter
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.pdf_intelligence.ocr import TesseractOcrExtractor
from app.infrastructure.pdf_intelligence.package_writer import PdfIntelligencePackageWriter
from app.infrastructure.pdf_intelligence.pymupdf_analyzer import PyMuPdfAnalyzer
from app.infrastructure.pdf_intelligence.report_exporter import PdfIntelligenceReportExporter
from app.infrastructure.jupyter_extractor.markdown_exporter import NotebookMarkdownExporter
from app.infrastructure.jupyter_extractor.notebook_parser import NotebookParser
from app.infrastructure.jupyter_extractor.report_exporter import NotebookExtractionReportExporter
from app.presentation.styles.theme import apply_dark_theme
from app.presentation.widgets.pdf2md_widget import Pdf2MdWidget
from app.presentation.widgets.pdf_page_image_exporter_widget import PdfPageImageExporterWidget
from app.presentation.widgets.pdf_intelligence_widget import PdfIntelligenceWidget
from app.presentation.widgets.jupyter_notebook_extractor_widget import JupyterNotebookExtractorWidget
from app.presentation.widgets.presentation_exporter_widget import PresentationExporterWidget
from app.application.services.presentation_output_planner import PresentationOutputPlanner
from app.application.services.presentation_export_service import PresentationExportService
from app.application.use_cases.run_presentation_export import RunPresentationExportUseCase
from app.infrastructure.presentation_export.libreoffice import LibreOfficeDetector, LibreOfficePresentationConverter
from app.infrastructure.presentation_export.report_exporter import PresentationReportExporter
from app.presentation.widgets.project_structure_generator_widget import ProjectStructureGeneratorWidget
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
    active_operations = ActiveOperationRegistry()
    operation_log_writer = OperationLogWriter(filesystem)

    parser = RobocopyOutputParser()
    command_builder = RobocopyCommandBuilder()
    robocopy_executor = RobocopyExecutor(command_builder, parser, filesystem, logger)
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
    selective_copy_service = BufferedSelectiveCopyService(filesystem, operation_log_writer)
    execute_selective_copy = ExecuteSelectiveCopyUseCase(
        build_copy_plan=build_copy_plan,
        executor=selective_copy_service,
        active_operations=active_operations,
        log_paths=log_paths,
        logger=logger,
    )
    cancel_active_operation = CancelActiveOperationUseCase(active_operations=active_operations, logger=logger)
    project_structure_generator = ProjectStructureGeneratorWidget(
        parser=ProjectStructureParser(),
        validator=ProjectStructureValidator(),
        service=ProjectStructureService(logger),
        templates_directory=Path(str(files("app.templates"))),
        logger=logger,
    )

    pdf_merger = MarkdownMerger(logger=logger)
    pdf_converter = PdfConverter(merger=pdf_merger, logger=logger)
    convert_pdfs_use_case = ConvertPdfsUseCase(converter=pdf_converter, logger=logger)
    merge_markdowns_use_case = MergeMarkdownsUseCase(merger=pdf_merger, logger=logger)
    pdf2md_widget = Pdf2MdWidget(
        convert_use_case=convert_pdfs_use_case,
        merge_use_case=merge_markdowns_use_case,
        logger=logger,
    )

    pdf_export_renderer = PdfiumPageRenderer()
    pdf_export_output_planner = OutputPathPlanner()
    pdf_export_service = PdfExportService(
        renderer=pdf_export_renderer,
        writer=AtomicPngWriter(),
        output_planner=pdf_export_output_planner,
        log_writer=operation_log_writer,
        logger=logger,
        stitcher=PageImageStitcher(),
    )
    pdf_export_widget = PdfPageImageExporterWidget(
        validate_use_case=ValidatePdfExportFilesUseCase(pdf_export_renderer),
        export_use_case=ExportPdfPagesUseCase(
            service=pdf_export_service,
            active_operations=active_operations,
            log_paths=log_paths,
            logger=logger,
        ),
        cancel_active_operation=cancel_active_operation,
        output_planner=pdf_export_output_planner,
        report_exporter=JsonPdfConversionReportExporter(),
        logger=logger,
    )

    pdf_intelligence_ocr = TesseractOcrExtractor()
    pdf_intelligence_reporter = PdfIntelligenceReportExporter()
    pdf_intelligence_package_writer = PdfIntelligencePackageWriter(
        renderer=pdf_export_renderer,
        image_writer=AtomicPngWriter(),
        atomic_writer=AtomicFileWriter(),
        ocr=pdf_intelligence_ocr,
        log_writer=operation_log_writer,
        logger=logger,
    )
    pdf_intelligence_service = PdfIntelligenceService(
        analyzer=PyMuPdfAnalyzer(logger),
        package_writer=pdf_intelligence_package_writer,
        output_planner=PdfIntelligenceOutputPlanner(),
        report_exporter=pdf_intelligence_reporter,
        ocr=pdf_intelligence_ocr,
        log_writer=operation_log_writer,
        logger=logger,
    )
    pdf_intelligence_widget = PdfIntelligenceWidget(
        validate_use_case=ValidatePdfExportFilesUseCase(pdf_export_renderer),
        run_use_case=RunPdfIntelligenceUseCase(
            service=pdf_intelligence_service,
            active_operations=active_operations,
            log_paths=log_paths,
            logger=logger,
        ),
        cancel_active_operation=cancel_active_operation,
        report_exporter=pdf_intelligence_reporter,
        ocr=pdf_intelligence_ocr,
        logger=logger,
    )

    notebook_reporter = NotebookExtractionReportExporter()
    notebook_service = JupyterExtractionService(
        parser=NotebookParser(),
        analyzer=JupyterNotebookAnalyzer(),
        markdown_exporter=NotebookMarkdownExporter(AtomicFileWriter(), logger),
        output_planner=JupyterOutputPlanner(),
        report_exporter=notebook_reporter,
        writer=AtomicFileWriter(),
        log_writer=operation_log_writer,
        logger=logger,
    )
    jupyter_extractor_widget = JupyterNotebookExtractorWidget(
        run_use_case=RunJupyterExtractionUseCase(
            service=notebook_service,
            active_operations=active_operations,
            log_paths=log_paths,
            logger=logger,
        ),
        cancel_active_operation=cancel_active_operation,
        report_exporter=notebook_reporter,
        logger=logger,
    )

    presentation_detector = LibreOfficeDetector()
    presentation_planner = PresentationOutputPlanner()
    presentation_reporter = PresentationReportExporter()
    presentation_service = PresentationExportService(
        converter=LibreOfficePresentationConverter(presentation_detector),
        pdf_renderer=pdf_export_renderer,
        pdf_export_service=pdf_export_service,
        planner=presentation_planner,
        reporter=presentation_reporter,
        log_writer=operation_log_writer,
        logger=logger,
    )
    presentation_exporter_widget = PresentationExporterWidget(
        run_use_case=RunPresentationExportUseCase(
            presentation_service, active_operations, log_paths, logger
        ),
        cancel_use_case=cancel_active_operation,
        detector=presentation_detector,
        planner=presentation_planner,
        reporter=presentation_reporter,
        logger=logger,
    )

    window = MainWindow(
        validator=validator,
        delete_validator=delete_validator,
        inspect_folder=inspect_folder,
        start_copy_job=start_copy_job,
        start_delete_job=start_delete_job,
        scan_for_duplicates=scan_for_duplicates,
        execute_selective_copy=execute_selective_copy,
        cancel_active_operation=cancel_active_operation,
        project_structure_generator=project_structure_generator,
        pdf2md_widget=pdf2md_widget,
        pdf_export_widget=pdf_export_widget,
        pdf_intelligence_widget=pdf_intelligence_widget,
        jupyter_extractor_widget=jupyter_extractor_widget,
        presentation_exporter_widget=presentation_exporter_widget,
        logger=logger,
    )
    return qt_app, window
