from __future__ import annotations

import io
import json
import logging
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

try:
    import pymupdf
    import pypdfium2
    from PIL import Image, ImageDraw
except ImportError:
    pymupdf = None

from app.application.services.pdf_intelligence_config import (
    ChunkingSettings,
    OcrSettings,
    OutputSettings,
    PdfIntelligenceConfig,
)
from app.application.services.pdf_intelligence_output_planner import (
    PdfIntelligenceOutputPlanner,
)
from app.application.services.pdf_intelligence_service import PdfIntelligenceService
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.pdf_intelligence_models import (
    PdfIntelligenceOperation,
    PdfIntelligencePhase,
    PdfIntelligenceRequest,
    PdfIntelligenceStatus,
)
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.pdf_export.page_image_writer import AtomicPngWriter
from app.infrastructure.pdf_export.pdfium_renderer import PdfiumPageRenderer
from app.infrastructure.pdf_intelligence.package_writer import PdfIntelligencePackageWriter
from app.infrastructure.pdf_intelligence.pymupdf_analyzer import PyMuPdfAnalyzer
from app.infrastructure.pdf_intelligence.report_exporter import PdfIntelligenceReportExporter


class UnavailableOcr:
    def availability(self) -> tuple[bool, str]:
        return False, "Tesseract unavailable for test."

    def extract_text(self, rendered_page: object, languages: str) -> str:
        raise AssertionError("OCR must not run when unavailable")


class FailingOcr:
    def availability(self) -> tuple[bool, None]:
        return True, None

    def extract_text(self, rendered_page: object, languages: str) -> str:
        raise RuntimeError("configured language data missing")


class CountingAnalyzer:
    def __init__(self) -> None:
        self.calls = 0
        self._delegate = PyMuPdfAnalyzer()

    def analyze(self, *args: object, **kwargs: object) -> object:
        self.calls += 1
        return self._delegate.analyze(*args, **kwargs)


@unittest.skipIf(pymupdf is None, "PDF dependencies not installed")
class PdfIntelligenceServiceIntegrationTests(unittest.TestCase):
    def _service(
        self, ocr: object | None = None, analyzer: object | None = None
    ) -> tuple[PdfIntelligenceService, PdfiumPageRenderer]:
        logger = logging.getLogger("pdf-intelligence-test")
        renderer = PdfiumPageRenderer()
        log_writer = OperationLogWriter(LocalFileSystem())
        ocr = ocr or UnavailableOcr()
        reporter = PdfIntelligenceReportExporter()
        package_writer = PdfIntelligencePackageWriter(
            renderer=renderer,
            image_writer=AtomicPngWriter(),
            atomic_writer=AtomicFileWriter(),
            ocr=ocr,
            log_writer=log_writer,
            logger=logger,
        )
        return (
            PdfIntelligenceService(
                analyzer=analyzer or PyMuPdfAnalyzer(logger),
                package_writer=package_writer,
                output_planner=PdfIntelligenceOutputPlanner(),
                report_exporter=reporter,
                ocr=ocr,
                log_writer=log_writer,
                logger=logger,
            ),
            renderer,
        )

    def _fixture(self, path: Path) -> None:
        document = pymupdf.open()
        page = document.new_page()
        page.insert_textbox(
            pymupdf.Rect(30, 30, 500, 350),
            " ".join(["searchable direct text"] * 35),
            fontsize=12,
        )
        for x in (50, 180, 310):
            page.draw_line((x, 400), (x, 500))
        for y in (400, 450, 500):
            page.draw_line((50, y), (310, y))
        for x, text in ((65, "Header A"), (195, "Header B")):
            page.insert_text((x, 430), text, fontsize=9)
        for x, text in ((65, "Value 1"), (195, "Value 2")):
            page.insert_text((x, 480), text, fontsize=9)
        scanned = document.new_page(width=500, height=700)
        image = Image.new("RGB", (500, 700), "white")
        ImageDraw.Draw(image).text((30, 30), "raster page", fill="black")
        stream = io.BytesIO()
        image.save(stream, "PNG")
        scanned.insert_image(scanned.rect, stream=stream.getvalue())
        document.save(path)
        document.close()

    def test_extract_writes_reconciled_package_and_optional_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            output = root / "out"
            output.mkdir()
            self._fixture(source)
            service, renderer = self._service()
            info = renderer.get_document_info(source)
            config = PdfIntelligenceConfig(
                output=OutputSettings(
                    markdown=True,
                    metadata_json=True,
                    jsonl_chunks=True,
                    extracted_images=True,
                    csv_tables=True,
                    retain_original_pdf=True,
                ),
                ocr=OcrSettings(enabled=True),
                chunking=ChunkingSettings(
                    enabled=True, chunk_size_chars=200, chunk_overlap_chars=20
                ),
            )
            events: list[object] = []
            result = service.run(
                PdfIntelligenceRequest(
                    sources=(info,),
                    destination=output,
                    config=config,
                    operation=PdfIntelligenceOperation.EXTRACT,
                    overwrite_policy=PdfExportOverwritePolicy.UNIQUE_FOLDER,
                ),
                job_id="testjob",
                log_file=root / "job.log",
                on_event=events.append,
                is_cancelled=lambda: False,
            )
            self.assertEqual(result.status, PdfIntelligenceStatus.COMPLETED_WITH_WARNINGS)
            document = result.documents[0]
            self.assertIsNotNone(document.analysis)
            self.assertTrue(document.analysis.page_ledger_complete)
            package = output / "source"
            self.assertTrue((package / "source.md").is_file())
            self.assertTrue((package / "source.metadata.json").is_file())
            self.assertTrue((package / "source.chunks.jsonl").is_file())
            self.assertTrue((package / "assets/pages/page_002.png").is_file())
            self.assertTrue(
                (package / "assets/tables/page_001_table_001.csv").is_file()
            )
            self.assertTrue((package / "original/source.pdf").is_file())
            self.assertTrue((package / "extraction_report.json").is_file())
            self.assertTrue((output / "batch_report.json").is_file())
            metadata = json.loads(
                (package / "source.metadata.json").read_text(encoding="utf-8")
            )
            self.assertEqual(metadata["page_count"], 2)
            self.assertFalse(metadata["ocr_available"])
            self.assertEqual(len(metadata["per_page_records"]), 2)
            self.assertIn("extraction_started_at", metadata)
            self.assertIn("extraction_completed_at", metadata)
            self.assertIn("tool_version", metadata)
            report = json.loads(
                (package / "extraction_report.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report["status"], "completed_with_warnings")
            self.assertFalse(report["cancelled"])
            chunk = json.loads(
                (package / "source.chunks.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()[0]
            )
            for key in (
                "chunk_id",
                "document_id",
                "source_pdf_sha256",
                "page_number_start",
                "page_number_end",
                "character_count",
                "extraction_method",
                "page_classification",
                "created_at",
            ):
                self.assertIn(key, chunk)
            markdown = (package / "source.md").read_text(encoding="utf-8")
            self.assertIn("## Page 1", markdown)
            self.assertIn("## Page 2", markdown)
            self.assertIn("Provenance:", markdown)
            self.assertTrue(events)

    def test_analyze_only_creates_no_output_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            output = root / "out"
            output.mkdir()
            self._fixture(source)
            service, renderer = self._service()
            result = service.run(
                PdfIntelligenceRequest(
                    sources=(renderer.get_document_info(source),),
                    destination=output,
                    config=PdfIntelligenceConfig(),
                    operation=PdfIntelligenceOperation.ANALYZE,
                ),
                job_id="analyze",
                log_file=root / "job.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )
            self.assertEqual(result.status, PdfIntelligenceStatus.COMPLETED)
            self.assertEqual(list(output.iterdir()), [])
            self.assertTrue(result.documents[0].analysis.page_ledger_complete)

    def test_analysis_time_page_count_is_authoritative_and_reconciled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            self._fixture(source)
            service, renderer = self._service()
            stale = replace(renderer.get_document_info(source), page_count=1)
            result = service.run(
                PdfIntelligenceRequest(
                    sources=(stale,),
                    destination=None,
                    config=PdfIntelligenceConfig(),
                    operation=PdfIntelligenceOperation.ANALYZE,
                ),
                job_id="reconcile",
                log_file=root / "job.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )
            analysis = result.documents[0].analysis
            self.assertEqual(analysis.page_count, 2)
            self.assertTrue(analysis.page_ledger_complete)
            self.assertTrue(
                any("Page count changed" in item for item in analysis.warnings)
            )

    def test_cancellation_preserves_completed_outputs_and_marks_reports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            output = root / "out"
            output.mkdir()
            self._fixture(source)
            service, renderer = self._service()
            cancelled = False

            def on_event(event: object) -> None:
                nonlocal cancelled
                if (
                    getattr(event, "phase", None)
                    == PdfIntelligencePhase.EXTRACTING_TEXT
                    and getattr(event, "current_page", 0) == 1
                ):
                    cancelled = True

            result = service.run(
                PdfIntelligenceRequest(
                    sources=(renderer.get_document_info(source),),
                    destination=output,
                    config=PdfIntelligenceConfig(),
                    operation=PdfIntelligenceOperation.EXTRACT,
                ),
                job_id="cancel",
                log_file=root / "job.log",
                on_event=on_event,
                is_cancelled=lambda: cancelled,
            )
            self.assertEqual(result.status, PdfIntelligenceStatus.CANCELLED)
            self.assertTrue(result.documents[0].analysis.page_ledger_complete)
            report = output / "source" / "extraction_report.json"
            self.assertTrue(report.is_file())
            self.assertTrue(json.loads(report.read_text(encoding="utf-8"))["cancelled"])
            self.assertTrue((output / "batch_report.json").is_file())

    def test_ocr_failure_does_not_prevent_scanned_page_screenshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            output = root / "out"
            output.mkdir()
            self._fixture(source)
            service, renderer = self._service(FailingOcr())
            result = service.run(
                PdfIntelligenceRequest(
                    sources=(renderer.get_document_info(source),),
                    destination=output,
                    config=PdfIntelligenceConfig(ocr=OcrSettings(enabled=True)),
                    operation=PdfIntelligenceOperation.EXTRACT,
                ),
                job_id="ocr-failure",
                log_file=root / "job.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )
            self.assertTrue((output / "source/assets/pages/page_002.png").is_file())
            scanned_page = result.documents[0].analysis.pages[1]
            self.assertTrue(
                any("OCR failed" in warning for warning in scanned_page.warnings)
            )

    def test_unchanged_analysis_is_reused_for_followup_extract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            output = root / "out"
            output.mkdir()
            self._fixture(source)
            analyzer = CountingAnalyzer()
            service, renderer = self._service(analyzer=analyzer)
            info = renderer.get_document_info(source)
            for operation in (
                PdfIntelligenceOperation.ANALYZE,
                PdfIntelligenceOperation.EXTRACT,
            ):
                service.run(
                    PdfIntelligenceRequest(
                        sources=(info,),
                        destination=output,
                        config=PdfIntelligenceConfig(),
                        operation=operation,
                    ),
                    job_id=operation.value,
                    log_file=root / f"{operation.value}.log",
                    on_event=lambda event: None,
                    is_cancelled=lambda: False,
                )
            self.assertEqual(analyzer.calls, 1)


if __name__ == "__main__":
    unittest.main()
