from __future__ import annotations

import sys
import tempfile
import unittest
import logging
from pathlib import Path
from PIL import Image, features

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.errors import PdfValidationError
from app.application.services.pdf_export_file_naming import OutputPathPlanner
from app.application.services.pdf_export_service import PdfExportService
from app.domain.enums import PdfBatchStatus, PdfExportOverwritePolicy
from app.domain.pdf_export_models import (
    ImageOutputFormat, PdfConversionRequest, StitchingOptions,
)
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.operation_log_writer import OperationLogWriter
from app.infrastructure.pdf_export.page_image_writer import AtomicPngWriter
from app.infrastructure.pdf_export.pdfium_renderer import PdfiumPageRenderer
from app.infrastructure.pdf_export.page_image_stitcher import PageImageStitcher

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None

try:
    import pymupdf
except ImportError:
    pymupdf = None


@unittest.skipIf(pdfium is None, "pypdfium2 is not installed")
class PdfiumRendererIntegrationTests(unittest.TestCase):
    def test_mixed_size_and_rotated_pages_render_to_decodable_pngs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "mixed_測試.pdf"
            document = pdfium.PdfDocument.new()
            portrait = document.new_page(612, 792)
            portrait.close()
            landscape = document.new_page(792, 612)
            landscape.close()
            rotated = document.new_page(612, 792)
            rotated.set_rotation(90)
            rotated.close()
            document.save(source)
            document.close()

            renderer = PdfiumPageRenderer()
            info = renderer.get_document_info(source)
            self.assertEqual(info.page_count, 3)

            output_sizes: list[tuple[int, int]] = []
            with renderer.open_document(source) as session:
                for index in range(session.page_count):
                    rendered = session.render_page(index, 150)
                    try:
                        destination = root / f"page-{index + 1}.png"
                        size = AtomicPngWriter().write_png(rendered, destination, overwrite=False)
                        self.assertGreater(size, 0)
                        output_sizes.append((rendered.width, rendered.height))
                    finally:
                        rendered.payload.close()

            self.assertGreater(output_sizes[0][1], output_sizes[0][0])
            self.assertGreater(output_sizes[1][0], output_sizes[1][1])
            self.assertGreater(output_sizes[2][0], output_sizes[2][1])

    def test_rejects_corrupted_pdf_even_with_pdf_extension(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corrupt.pdf"
            path.write_bytes(b"%PDF-1.7\nnot a real document")
            with self.assertRaises(PdfValidationError):
                PdfiumPageRenderer().get_document_info(path)

    def test_rejects_non_pdf_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fake.pdf"
            path.write_text("plain text", encoding="utf-8")
            with self.assertRaises(PdfValidationError):
                PdfiumPageRenderer().get_document_info(path)

    @unittest.skipIf(pymupdf is None, "PyMuPDF is not installed to create an encrypted fixture")
    def test_rejects_password_protected_pdf_without_password(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "protected.pdf"
            document = pymupdf.open()
            document.new_page()
            document.save(
                path,
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                user_pw="secret",
                owner_pw="owner-secret",
            )
            document.close()
            with self.assertRaises(PdfValidationError) as context:
                PdfiumPageRenderer().get_document_info(path)
            self.assertIn("password", str(context.exception).lower())

    def test_real_service_exports_one_verified_png_for_every_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "batch.pdf"
            document = pdfium.PdfDocument.new()
            for width, height in ((612, 792), (792, 612), (400, 400)):
                page = document.new_page(width, height)
                page.close()
            document.save(source)
            document.close()

            renderer = PdfiumPageRenderer()
            info = renderer.get_document_info(source)
            output = root / "out"
            output.mkdir()
            service = PdfExportService(
                renderer=renderer,
                writer=AtomicPngWriter(),
                output_planner=OutputPathPlanner(),
                log_writer=OperationLogWriter(LocalFileSystem()),
                logger=logging.getLogger("test.pdfium-service"),
            )
            result = service.convert(
                PdfConversionRequest(
                    sources=(info,),
                    destination=output,
                    dpi=150,
                    selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                    effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                ),
                job_id="integration",
                log_file=root / "integration.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )

            self.assertEqual(result.status, PdfBatchStatus.COMPLETED_SUCCESSFULLY)
            self.assertEqual(result.total_declared_pages, 3)
            self.assertEqual(result.successful_pages, 3)
            self.assertTrue(result.pdf_results[0].has_complete_page_ledger)
            self.assertTrue(all(page.output_path and page.output_path.exists() for page in result.pdf_results[0].page_results))

    @unittest.skipUnless(features.check("webp"), "Pillow WebP support is unavailable")
    def test_real_service_exports_lossless_webp_pages_and_stitch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / "webp.pdf"
            document = pdfium.PdfDocument.new()
            for _ in range(2):
                page = document.new_page(200, 200); page.close()
            document.save(source); document.close()
            renderer = PdfiumPageRenderer(); info = renderer.get_document_info(source)
            output = root / "out"; output.mkdir()
            service = PdfExportService(
                renderer=renderer, writer=AtomicPngWriter(),
                output_planner=OutputPathPlanner(),
                log_writer=OperationLogWriter(LocalFileSystem()),
                logger=logging.getLogger("test.pdfium-webp"),
                stitcher=PageImageStitcher(),
            )
            result = service.convert(
                PdfConversionRequest(
                    (info,), output, 150, PdfExportOverwritePolicy.SKIP,
                    PdfExportOverwritePolicy.SKIP,
                    StitchingOptions(enabled=True, page_spacing_px=0),
                    image_format=ImageOutputFormat.WEBP_LOSSLESS,
                ),
                job_id="webp", log_file=root / "webp.log",
                on_event=lambda event: None, is_cancelled=lambda: False,
            )
            pdf = result.pdf_results[0]
            self.assertTrue(pdf.is_fully_successful)
            self.assertTrue(all(page.output_path.suffix == ".webp" for page in pdf.page_results))
            self.assertEqual(pdf.stitching.output_path.suffix, ".webp")
            with Image.open(pdf.page_results[0].output_path) as image:
                self.assertEqual(image.format, "WEBP")
            with Image.open(pdf.stitching.output_path) as image:
                self.assertEqual(image.format, "WEBP")


if __name__ == "__main__":
    unittest.main()
