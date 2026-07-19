"""Pure configurable page and document classification rules."""

from __future__ import annotations

from collections import Counter

from app.application.services.pdf_intelligence_config import ClassificationSettings
from app.domain.pdf_intelligence_models import PdfClassification, PdfPageAnalysis


def classify_page(
    *,
    text_chars: int,
    words: int,
    image_count: int,
    image_coverage_ratio: float,
    largest_image_coverage_ratio: float,
    settings: ClassificationSettings,
) -> PdfClassification:
    has_text = (
        text_chars >= settings.min_text_chars_for_text_page
        or words >= settings.min_words_for_text_page
    )
    near_zero_text = text_chars < max(10, settings.min_text_chars_for_text_page // 4)
    full_page_image = largest_image_coverage_ratio >= settings.full_page_image_coverage_threshold
    image_heavy = image_coverage_ratio >= settings.image_heavy_coverage_threshold

    if near_zero_text and image_count == 0:
        return PdfClassification.BLANK
    if near_zero_text and full_page_image:
        return PdfClassification.SCANNED
    if has_text and full_page_image:
        return PdfClassification.MIXED
    if has_text and (image_heavy or image_count >= 4):
        return PdfClassification.IMAGE_HEAVY
    if has_text:
        return PdfClassification.TEXT_BASED
    if image_count:
        return PdfClassification.IMAGE_HEAVY
    return PdfClassification.BLANK


def aggregate_document_classification(
    pages: tuple[PdfPageAnalysis, ...],
) -> PdfClassification:
    if not pages:
        return PdfClassification.FAILED
    counts = Counter(page.classification for page in pages)
    if counts[PdfClassification.FAILED] == len(pages):
        return PdfClassification.FAILED
    if counts[PdfClassification.FAILED]:
        return PdfClassification.MIXED
    meaningful = {
        classification
        for classification, count in counts.items()
        if count and classification not in {PdfClassification.BLANK, PdfClassification.FAILED}
    }
    if not meaningful:
        return PdfClassification.BLANK
    if len(meaningful) == 1:
        return next(iter(meaningful))
    return PdfClassification.MIXED
