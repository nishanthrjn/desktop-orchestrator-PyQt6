from __future__ import annotations

import logging
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    import pymupdf
except ImportError:
    pymupdf = None

from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QApplication

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.services.pdf_intelligence_output_planner import (
    PdfIntelligenceOutputPlanner,
)
from app.application.services.pdf_intelligence_service import PdfIntelligenceService
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.run_pdf_intelligence import RunPdfIntelligenceUseCase
from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.log_paths import LogPathStrategy
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.pdf_export.page_image_writer import AtomicPngWriter
from app.infrastructure.pdf_export.pdfium_renderer import PdfiumPageRenderer
from app.infrastructure.pdf_intelligence.ocr import TesseractOcrExtractor
from app.infrastructure.pdf_intelligence.package_writer import PdfIntelligencePackageWriter
from app.infrastructure.pdf_intelligence.pymupdf_analyzer import PyMuPdfAnalyzer
from app.infrastructure.pdf_intelligence.report_exporter import PdfIntelligenceReportExporter
from app.presentation.widgets.pdf_intelligence_widget import PdfIntelligenceWidget


@unittest.skipIf(pymupdf is None, "PyMuPDF is not installed")
class PdfIntelligenceWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_background_validation_and_analyze_only_keep_ui_responsive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "widget.pdf"
            output = root / "out"
            output.mkdir()
            document = pymupdf.open()
            page = document.new_page()
            page.insert_textbox(
                pymupdf.Rect(20, 20, 400, 300),
                " ".join(["responsive searchable text"] * 30),
            )
            document.save(source)
            document.close()

            logger = logging.getLogger("test.pdf-intelligence-widget")
            filesystem = LocalFileSystem()
            log_writer = OperationLogWriter(filesystem)
            renderer = PdfiumPageRenderer()
            active = ActiveOperationRegistry()
            ocr = TesseractOcrExtractor()
            reporter = PdfIntelligenceReportExporter()
            package_writer = PdfIntelligencePackageWriter(
                renderer=renderer,
                image_writer=AtomicPngWriter(),
                atomic_writer=AtomicFileWriter(),
                ocr=ocr,
                log_writer=log_writer,
                logger=logger,
            )
            service = PdfIntelligenceService(
                analyzer=PyMuPdfAnalyzer(logger),
                package_writer=package_writer,
                output_planner=PdfIntelligenceOutputPlanner(),
                report_exporter=reporter,
                ocr=ocr,
                log_writer=log_writer,
                logger=logger,
            )
            widget = PdfIntelligenceWidget(
                validate_use_case=ValidatePdfExportFilesUseCase(renderer),
                run_use_case=RunPdfIntelligenceUseCase(
                    service=service,
                    active_operations=active,
                    log_paths=LogPathStrategy(root / "logs"),
                    logger=logger,
                ),
                cancel_active_operation=CancelActiveOperationUseCase(active, logger),
                report_exporter=reporter,
                ocr=ocr,
                logger=logger,
            )
            widget._validate_paths((source,))
            self.assertTrue(self._wait_until(lambda: not widget.is_busy))
            self.assertEqual(widget._model.rowCount(), 1)
            widget.destination_edit.setText(str(output))
            widget.analyze_button.click()
            self.assertTrue(self._wait_until(lambda: not widget.is_busy))
            self.assertIsNotNone(widget._last_result)
            self.assertEqual(widget._last_result.total_pages, 1)
            self.assertEqual(list(output.iterdir()), [])
            self.assertEqual(widget.page_table.rowCount(), 1)
            widget.close()
            widget.deleteLater()
            self.app.processEvents()

    @classmethod
    def _wait_until(cls, predicate: object, timeout_seconds: float = 8.0) -> bool:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            cls.app.processEvents()
            if predicate():  # type: ignore[operator]
                return True
            QThread.msleep(5)
        cls.app.processEvents()
        return bool(predicate())  # type: ignore[operator]


if __name__ == "__main__":
    unittest.main()
