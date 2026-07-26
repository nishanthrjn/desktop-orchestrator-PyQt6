from __future__ import annotations

import json
import logging
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from app.application.services.presentation_export_service import PresentationExportService
from app.application.services.presentation_output_planner import PresentationOutputPlanner
from app.domain.enums import PdfBatchStatus, PdfExportOverwritePolicy, PdfFileStatus, PdfPageStatus
from app.domain.pdf_export_models import (
    BatchConversionResult, ImageOutputFormat, PageConversionResult, PdfConversionResult,
)
from app.domain.presentation_export_models import (
    BackendInfo, PresentationOptions, PresentationRequest, PresentationStatus,
    PresentationToPdfResult,
)
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.presentation_export.report_exporter import PresentationReportExporter
from app.infrastructure.presentation_export.validation import validate_pptx


def make_source(root: Path):
    path = root / "deck.pptx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "x"); archive.writestr("ppt/presentation.xml", "x")
        archive.writestr("ppt/slides/slide1.xml", "x"); archive.writestr("ppt/slides/slide2.xml", "x")
    return validate_pptx(path)


class FakeConverter:
    def __init__(self, success: bool = True) -> None: self.success = success
    def get_backend_info(self, path=None): return BackendInfo(True, executable=Path("soffice.exe"), version="test")
    def convert_to_pdf(self, source, output, options, *, is_cancelled):
        if not self.success: return PresentationToPdfResult(False, error_message="conversion failed")
        output.mkdir(parents=True, exist_ok=True); pdf = output / "deck.pdf"; pdf.write_bytes(b"%PDF")
        return PresentationToPdfResult(True, pdf, 0, "ok", "")


class Session:
    page_count = 2
    def __enter__(self): return self
    def __exit__(self, *args): pass
class Renderer:
    def open_document(self, path): return Session()


class FakePdfExport:
    def __init__(self) -> None: self.called = False; self.request = None
    def convert(self, request, **kwargs):
        self.called = True; self.request = request; now = datetime.now().astimezone(); folder = request.destination / "deck"; folder.mkdir(parents=True, exist_ok=True)
        pages = []
        for number in (1, 2):
            path = folder / f"deck_page_{number:03d}.png"; path.write_bytes(b"png")
            pages.append(PageConversionResult(request.sources[0].path, number, PdfPageStatus.SUCCESS, path, 3))
        pdf = PdfConversionResult(request.sources[0].path, folder, 2, 2, PdfFileStatus.COMPLETED, tuple(pages), now, now)
        return BatchConversionResult("pdf", PdfBatchStatus.COMPLETED_SUCCESSFULLY, request, (pdf,), now, now, kwargs["log_file"])


class PresentationExportServiceTests(unittest.TestCase):
    def service(self, converter, pdf):
        return PresentationExportService(
            converter=converter, pdf_renderer=Renderer(), pdf_export_service=pdf,
            planner=PresentationOutputPlanner(), reporter=PresentationReportExporter(AtomicFileWriter()),
            log_writer=OperationLogWriter(LocalFileSystem()), logger=logging.getLogger("test.pptx"),
        )
    def test_success_reuses_pdf_export_and_removes_intermediate_only_after_success(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); destination = root / "out"; destination.mkdir(); source = make_source(root); pdf = FakePdfExport()
            request = PresentationRequest((source,), destination, PresentationOptions(
                selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                keep_generated_pdf=False,
                compress_images=True,
                image_format=ImageOutputFormat.WEBP_LOSSLESS,
            ))
            result = self.service(FakeConverter(), pdf).run(request, job_id="job", log_file=root / "job.log", on_event=lambda e: None, is_cancelled=lambda: False)
            self.assertTrue(pdf.called); self.assertEqual(result.results[0].status, PresentationStatus.COMPLETED)
            self.assertFalse(pdf.request.compression.enabled)
            self.assertEqual(pdf.request.image_format, ImageOutputFormat.WEBP_LOSSLESS)
            self.assertIsNone(result.results[0].generated_pdf_path); self.assertEqual(result.results[0].successful_images, 2)
            self.assertTrue(result.report_path.is_file())
            report = json.loads(result.report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["total_presentations"], 1)
            self.assertEqual(report["successful_presentations"], 1)
            self.assertEqual(report["warning_presentations"], 0)
            self.assertEqual(report["failed_presentations"], 0)
    def test_pdf_conversion_failure_does_not_call_image_export(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); destination = root / "out"; destination.mkdir(); source = make_source(root); pdf = FakePdfExport()
            request = PresentationRequest((source,), destination, PresentationOptions(
                selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
            ))
            result = self.service(FakeConverter(False), pdf).run(request, job_id="job", log_file=root / "job.log", on_event=lambda e: None, is_cancelled=lambda: False)
            self.assertFalse(pdf.called); self.assertEqual(result.results[0].status, PresentationStatus.FAILED)


if __name__ == "__main__": unittest.main()
