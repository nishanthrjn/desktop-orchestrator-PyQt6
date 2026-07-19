from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

try:
    import pymupdf
    from PIL import Image, ImageDraw
except ImportError:
    pymupdf = None

from app.application.services.pdf_intelligence_config import ClassificationSettings
from app.domain.pdf_intelligence_models import PdfClassification
from app.infrastructure.pdf_intelligence.pymupdf_analyzer import (
    PdfCorruptedError,
    PdfEncryptedError,
    PyMuPdfAnalyzer,
)


@unittest.skipIf(pymupdf is None, "PyMuPDF/Pillow not installed")
class PdfIntelligenceAnalyzerTests(unittest.TestCase):
    def test_analyzes_and_reconciles_text_scanned_blank_and_rotated_pages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "fixture.pdf"
            document = pymupdf.open()
            text_page = document.new_page()
            text_page.insert_textbox(
                pymupdf.Rect(40, 40, 500, 300),
                " ".join(["direct searchable text"] * 30),
                fontsize=12,
            )
            scanned_page = document.new_page(width=600, height=800)
            image = Image.new("RGB", (600, 800), "white")
            ImageDraw.Draw(image).text((40, 40), "scanned image text", fill="black")
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            scanned_page.insert_image(scanned_page.rect, stream=buffer.getvalue())
            document.new_page()
            mixed = document.new_page(width=600, height=800)
            mixed.insert_image(mixed.rect, stream=buffer.getvalue())
            mixed.insert_textbox(
                pymupdf.Rect(30, 30, 560, 350),
                " ".join(["searchable mixed text"] * 30),
                fontsize=12,
            )
            image_heavy = document.new_page(width=600, height=800)
            for rectangle in (
                pymupdf.Rect(20, 20, 280, 360),
                pymupdf.Rect(320, 20, 580, 360),
                pymupdf.Rect(20, 420, 280, 760),
                pymupdf.Rect(320, 420, 580, 760),
            ):
                image_heavy.insert_image(rectangle, stream=buffer.getvalue())
            image_heavy.insert_textbox(
                pymupdf.Rect(40, 370, 560, 420),
                " ".join(["caption text"] * 25),
                fontsize=9,
            )
            rotated = document.new_page()
            rotated.insert_text((50, 50), " ".join(["rotated text"] * 30))
            rotated.set_rotation(90)
            document.save(source)
            document.close()

            result = PyMuPdfAnalyzer().analyze(
                source,
                ClassificationSettings(),
                is_cancelled=lambda: False,
            )
            self.assertEqual(result.page_count, 6)
            self.assertTrue(result.page_ledger_complete)
            self.assertEqual(result.pages[0].classification, PdfClassification.TEXT_BASED)
            self.assertEqual(result.pages[1].classification, PdfClassification.SCANNED)
            self.assertEqual(result.pages[2].classification, PdfClassification.BLANK)
            self.assertEqual(result.pages[3].classification, PdfClassification.MIXED)
            self.assertEqual(
                result.pages[4].classification, PdfClassification.IMAGE_HEAVY
            )
            self.assertEqual(result.pages[5].rotation, 90)
            self.assertEqual(result.classification, PdfClassification.MIXED)

    def test_corrupt_pdf_is_reported_as_corrupted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "corrupt.pdf"
            source.write_bytes(b"%PDF-1.7\nnot a real document")
            with self.assertRaises(PdfCorruptedError):
                PyMuPdfAnalyzer().analyze(
                    source,
                    ClassificationSettings(),
                    is_cancelled=lambda: False,
                )

    def test_encrypted_pdf_is_reported_as_encrypted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "encrypted.pdf"
            document = pymupdf.open()
            document.new_page()
            document.save(
                source,
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw="owner-secret",
                user_pw="user-secret",
            )
            document.close()
            with self.assertRaises(PdfEncryptedError):
                PyMuPdfAnalyzer().analyze(
                    source,
                    ClassificationSettings(),
                    is_cancelled=lambda: False,
                )


if __name__ == "__main__":
    unittest.main()
