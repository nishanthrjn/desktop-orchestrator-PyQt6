from __future__ import annotations

import unittest

from app.application.services.pdf_intelligence_classifier import (
    aggregate_document_classification,
    classify_page,
)
from app.application.services.pdf_intelligence_config import ClassificationSettings
from app.domain.pdf_intelligence_models import PdfClassification, PdfPageAnalysis


def page(number: int, classification: PdfClassification) -> PdfPageAnalysis:
    return PdfPageAnalysis(
        page_number=number,
        width=100,
        height=100,
        rotation=0,
        direct_text_char_count=0,
        direct_word_count=0,
        text_block_count=0,
        image_count=0,
        estimated_image_coverage_ratio=0,
        has_large_full_page_image=False,
        has_extractable_text=False,
        classification=classification,
    )


class PdfIntelligenceClassifierTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = ClassificationSettings()

    def test_classifies_text_scanned_mixed_image_and_blank(self) -> None:
        self.assertEqual(
            classify_page(
                text_chars=200,
                words=40,
                image_count=0,
                image_coverage_ratio=0,
                largest_image_coverage_ratio=0,
                settings=self.settings,
            ),
            PdfClassification.TEXT_BASED,
        )
        self.assertEqual(
            classify_page(
                text_chars=0,
                words=0,
                image_count=1,
                image_coverage_ratio=0.95,
                largest_image_coverage_ratio=0.95,
                settings=self.settings,
            ),
            PdfClassification.SCANNED,
        )
        self.assertEqual(
            classify_page(
                text_chars=200,
                words=40,
                image_count=1,
                image_coverage_ratio=0.9,
                largest_image_coverage_ratio=0.9,
                settings=self.settings,
            ),
            PdfClassification.MIXED,
        )
        self.assertEqual(
            classify_page(
                text_chars=200,
                words=40,
                image_count=6,
                image_coverage_ratio=0.5,
                largest_image_coverage_ratio=0.2,
                settings=self.settings,
            ),
            PdfClassification.IMAGE_HEAVY,
        )
        self.assertEqual(
            classify_page(
                text_chars=0,
                words=0,
                image_count=0,
                image_coverage_ratio=0,
                largest_image_coverage_ratio=0,
                settings=self.settings,
            ),
            PdfClassification.BLANK,
        )

    def test_document_aggregation_is_page_derived(self) -> None:
        self.assertEqual(
            aggregate_document_classification(
                (
                    page(1, PdfClassification.TEXT_BASED),
                    page(2, PdfClassification.SCANNED),
                )
            ),
            PdfClassification.MIXED,
        )
        self.assertEqual(
            aggregate_document_classification(
                (
                    page(1, PdfClassification.TEXT_BASED),
                    page(2, PdfClassification.BLANK),
                )
            ),
            PdfClassification.TEXT_BASED,
        )
        self.assertEqual(
            aggregate_document_classification(
                (
                    page(1, PdfClassification.TEXT_BASED),
                    page(2, PdfClassification.FAILED),
                )
            ),
            PdfClassification.MIXED,
        )


if __name__ == "__main__":
    unittest.main()
