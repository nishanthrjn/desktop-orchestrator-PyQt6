from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import (
    PdfBatchStatus,
    PdfExportOverwritePolicy,
    PdfFileStatus,
    PdfPageStatus,
)
from app.domain.pdf_export_models import (
    BatchConversionResult,
    PageConversionResult,
    PdfConversionRequest,
    PdfConversionResult,
    PdfDocumentInfo,
)
from app.infrastructure.pdf_export.report_exporter import JsonPdfConversionReportExporter


class PdfExportReportTests(unittest.TestCase):
    def test_json_report_contains_page_ledger_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            now = datetime.now(timezone.utc)
            source = root / "測試.pdf"
            info = PdfDocumentInfo(source, 1, 10, 1)
            request = PdfConversionRequest(
                sources=(info,),
                destination=root,
                dpi=200,
                selected_overwrite_policy=PdfExportOverwritePolicy.ASK,
                effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
            )
            page = PageConversionResult(
                pdf_path=source,
                page_number=1,
                status=PdfPageStatus.SUCCESS,
                output_path=root / "測試" / "測試_page_001.png",
                byte_size=123,
            )
            pdf = PdfConversionResult(
                source_pdf=source,
                output_directory=root / "測試",
                validated_page_count=1,
                declared_page_count=1,
                status=PdfFileStatus.COMPLETED,
                page_results=(page,),
                started_at=now,
                ended_at=now,
            )
            result = BatchConversionResult(
                job_id="abc12345",
                status=PdfBatchStatus.COMPLETED_SUCCESSFULLY,
                request=request,
                pdf_results=(pdf,),
                started_at=now,
                ended_at=now,
                log_file=root / "job.log",
            )

            report = JsonPdfConversionReportExporter().export_json(result, root / "report.json")
            payload = json.loads(report.read_text(encoding="utf-8"))

            self.assertEqual(payload["schema_version"], 3)
            self.assertEqual(payload["total_declared_pages"], 1)
            self.assertEqual(payload["successful_pages"], 1)
            self.assertEqual(payload["image_format"], "PNG")
            self.assertEqual(payload["image_extension"], ".png")
            self.assertEqual(payload["stitched_image_format"], "PNG")
            self.assertTrue(payload["lossless"])
            self.assertFalse(payload["png_compression_enabled"])
            self.assertEqual(payload["png_compression_level"], 9)
            self.assertEqual(payload["pdf_results"][0]["page_results"][0]["page_number"], 1)
            self.assertEqual(payload["pdf_results"][0]["expected_page_numbers"], [1])
            self.assertEqual(len(payload["pdf_results"][0]["output_files_created_during_run"]), 1)
            self.assertFalse(payload["pdf_results"][0]["stitching_enabled"])
            self.assertEqual(
                payload["pdf_results"][0]["stitching_status"], "NotRequested"
            )
            self.assertIn("stitched_image_path", payload["pdf_results"][0])
            self.assertIn("stitching_warnings", payload["pdf_results"][0])
            self.assertIn("stitching_error_message", payload["pdf_results"][0])
            self.assertIn("測試", report.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
