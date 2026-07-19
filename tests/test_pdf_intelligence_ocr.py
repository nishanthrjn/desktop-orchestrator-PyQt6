from __future__ import annotations

import unittest
from unittest.mock import patch

from app.infrastructure.pdf_intelligence.ocr import TesseractOcrExtractor


class PdfIntelligenceOcrTests(unittest.TestCase):
    def test_missing_tesseract_is_non_fatal_capability_result(self) -> None:
        with patch(
            "app.infrastructure.pdf_intelligence.ocr.shutil.which",
            return_value=None,
        ):
            available, reason = TesseractOcrExtractor().availability()
        self.assertFalse(available)
        self.assertTrue(reason)


if __name__ == "__main__":
    unittest.main()
