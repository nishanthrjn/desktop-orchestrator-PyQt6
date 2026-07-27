from __future__ import annotations

import logging
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QApplication
from PIL import features

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.services.pdf_export_file_naming import OutputPathPlanner
from app.application.services.pdf_export_service import PdfExportService
from app.application.use_cases.cancel_active_operation import CancelActiveOperationUseCase
from app.application.use_cases.export_pdf_pages import ExportPdfPagesUseCase
from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.domain.enums import PdfBatchStatus
from app.domain.pdf_export_models import ImageOutputFormat
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.log_paths import LogPathStrategy
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.pdf_export.page_image_writer import AtomicPngWriter
from app.infrastructure.pdf_export.page_image_stitcher import PageImageStitcher
from app.infrastructure.pdf_export.pdfium_renderer import PdfiumPageRenderer
from app.infrastructure.pdf_export.report_exporter import JsonPdfConversionReportExporter
from app.presentation.widgets.pdf_page_image_exporter_widget import PdfPageImageExporterWidget

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None


@unittest.skipIf(pdfium is None, "pypdfium2 is not installed")
class PdfExportWidgetIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_background_validation_and_conversion_complete_without_blocking_ui(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "widget.pdf"
            output = root / "output"
            output.mkdir()
            document = pdfium.PdfDocument.new()
            for _ in range(2):
                page = document.new_page(300, 400)
                page.close()
            document.save(source)
            document.close()

            logger = logging.getLogger("test.pdf-export-widget")
            active_operations = ActiveOperationRegistry()
            filesystem = LocalFileSystem()
            planner = OutputPathPlanner()
            renderer = PdfiumPageRenderer()
            service = PdfExportService(
                renderer=renderer,
                writer=AtomicPngWriter(),
                output_planner=planner,
                log_writer=OperationLogWriter(filesystem),
                logger=logger,
                stitcher=PageImageStitcher(),
            )
            cancel = CancelActiveOperationUseCase(active_operations, logger)
            widget = PdfPageImageExporterWidget(
                validate_use_case=ValidatePdfExportFilesUseCase(renderer),
                export_use_case=ExportPdfPagesUseCase(
                    service,
                    active_operations,
                    LogPathStrategy(root / "logs"),
                    logger,
                ),
                cancel_active_operation=cancel,
                output_planner=planner,
                report_exporter=JsonPdfConversionReportExporter(),
                logger=logger,
            )

            widget._validate_paths((source,))
            self.assertTrue(self._wait_until(lambda: not widget.is_busy))
            self.assertEqual(widget._table_model.rowCount(), 1)
            self.assertFalse(widget.stitch_checkbox.isChecked())
            self.assertFalse(widget.compress_checkbox.isChecked())
            self.assertEqual(widget.format_combo.currentData(), ImageOutputFormat.PNG)
            self.assertEqual(widget.format_combo.count(), 2)
            self.assertEqual(widget.stitch_format_combo.count(), 3)
            self.assertIsNone(widget.stitch_format_combo.currentData())

            widget.destination_edit.setText(str(output))
            widget._validate_destination()
            self.assertTrue(widget.convert_button.isEnabled())
            widget.stitch_checkbox.setChecked(True)
            widget.compress_checkbox.setChecked(True)
            if features.check("webp"):
                index = widget.stitch_format_combo.findData(
                    ImageOutputFormat.WEBP_LOSSLESS
                )
                self.assertGreaterEqual(index, 0)
                widget.stitch_format_combo.setCurrentIndex(index)
            widget._start_export()
            self.assertTrue(self._wait_until(lambda: not widget.is_busy))

            self.assertIsNotNone(widget._last_result)
            self.assertEqual(widget._last_result.status, PdfBatchStatus.COMPLETED_SUCCESSFULLY)
            self.assertEqual(widget._last_result.successful_pages, 2)
            self.assertTrue(widget._last_result.request.compression.enabled)
            stitching = widget._last_result.pdf_results[0].stitching
            self.assertEqual(stitching.status.value, "Success")
            self.assertTrue(stitching.output_path.is_file())
            self.assertEqual(
                stitching.output_path.suffix,
                ".webp" if features.check("webp") else ".png",
            )
            widget.close()
            widget.deleteLater()
            self.app.processEvents()

    @classmethod
    def _wait_until(cls, predicate: object, timeout_seconds: float = 5.0) -> bool:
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
