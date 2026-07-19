from __future__ import annotations

import unittest

from app.domain.pdf_intelligence_models import PdfClassification, VisualArchiveMode
from app.infrastructure.pdf_intelligence.package_writer import (
    should_render_screenshot,
)


class PdfIntelligenceVisualArchiveTests(unittest.TestCase):
    def test_mode_selection_is_classification_aware(self) -> None:
        self.assertFalse(
            should_render_screenshot(
                PdfClassification.SCANNED, VisualArchiveMode.DISABLED
            )
        )
        self.assertTrue(
            should_render_screenshot(
                PdfClassification.SCANNED, VisualArchiveMode.SCANNED_ONLY
            )
        )
        self.assertFalse(
            should_render_screenshot(
                PdfClassification.TEXT_BASED, VisualArchiveMode.VISUALLY_COMPLEX
            )
        )
        self.assertTrue(
            should_render_screenshot(
                PdfClassification.IMAGE_HEAVY,
                VisualArchiveMode.VISUALLY_COMPLEX,
            )
        )
        self.assertTrue(
            should_render_screenshot(
                PdfClassification.BLANK, VisualArchiveMode.ALL_PAGES
            )
        )


if __name__ == "__main__":
    unittest.main()
