"""Incremental PyMuPDF page analysis with deterministic reconciliation."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from app.application.services.pdf_intelligence_classifier import (
    aggregate_document_classification,
    classify_page,
)
from app.application.services.pdf_intelligence_config import ClassificationSettings
from app.application.services.page_ledger import reconcile_page_ledger
from app.domain.pdf_intelligence_models import (
    PdfClassification,
    PdfDocumentAnalysis,
    PdfPageAnalysis,
)
from app.infrastructure.filesystem.atomic_file_writer import sha256_file

CancellationCheck = Callable[[], bool]
PageCallback = Callable[[PdfPageAnalysis, int], None]


class AnalysisCancelled(RuntimeError):
    pass


class PdfEncryptedError(RuntimeError):
    pass


class PdfCorruptedError(RuntimeError):
    pass


class PyMuPdfAnalyzer:
    """Analyze each page without retaining native page or image objects."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self._logger = logger or logging.getLogger(__name__)

    @staticmethod
    def is_available() -> bool:
        try:
            import pymupdf  # noqa: F401

            return True
        except ImportError:
            return False

    def analyze(
        self,
        source: Path,
        settings: ClassificationSettings,
        *,
        is_cancelled: CancellationCheck,
        on_page: PageCallback | None = None,
    ) -> PdfDocumentAnalysis:
        try:
            import pymupdf
        except ImportError as exc:
            raise RuntimeError(
                "PyMuPDF is not installed. Install the pdf-intelligence optional dependency."
            ) from exc

        initial_stat = source.stat()
        source_hash = sha256_file(source)
        try:
            document = pymupdf.open(str(source))
        except Exception as exc:
            raise PdfCorruptedError(f"Cannot open {source.name}: {exc}") from exc

        try:
            if document.needs_pass or document.is_encrypted:
                raise PdfEncryptedError(
                    f"{source.name} is encrypted or password-protected and cannot be analyzed."
                )
            page_count = int(document.page_count)
            if page_count < 1:
                raise PdfCorruptedError(f"{source.name} does not contain any pages.")
            title = (document.metadata or {}).get("title") or None
            records: list[PdfPageAnalysis] = []
            for page_index in range(page_count):
                if is_cancelled():
                    raise AnalysisCancelled("PDF analysis was cancelled.")
                page_number = page_index + 1
                try:
                    record = _analyze_page(document[page_index], page_number, settings)
                except Exception as exc:
                    self._logger.exception(
                        "Page analysis failed: source=%s page=%s", source, page_number
                    )
                    record = PdfPageAnalysis(
                        page_number=page_number,
                        width=0,
                        height=0,
                        rotation=0,
                        direct_text_char_count=0,
                        direct_word_count=0,
                        text_block_count=0,
                        image_count=0,
                        estimated_image_coverage_ratio=0,
                        has_large_full_page_image=False,
                        has_extractable_text=False,
                        classification=PdfClassification.FAILED,
                        errors=(str(exc) or exc.__class__.__name__,),
                    )
                records.append(record)
                if on_page:
                    on_page(record, page_count)

            reconciled = _reconcile_pages(records, page_count)
            errors = tuple(
                f"Page {page.page_number}: {message}"
                for page in reconciled
                for message in page.errors
            )
            final_stat = source.stat()
            warnings: tuple[str, ...] = ()
            if (
                final_stat.st_size != initial_stat.st_size
                or final_stat.st_mtime_ns != initial_stat.st_mtime_ns
            ):
                warnings = (
                    "Source PDF changed while it was being analyzed; extraction must revalidate it.",
                )
            return PdfDocumentAnalysis(
                source_pdf=source,
                source_pdf_sha256=source_hash,
                page_count=page_count,
                classification=aggregate_document_classification(reconciled),
                pages=reconciled,
                title=title,
                warnings=warnings,
                errors=errors,
            )
        finally:
            document.close()


def _analyze_page(
    page: object,
    page_number: int,
    settings: ClassificationSettings,
) -> PdfPageAnalysis:
    rect = page.rect  # type: ignore[union-attr]
    width = float(rect.width)
    height = float(rect.height)
    page_area = max(1.0, width * height)
    text = page.get_text("text") or ""  # type: ignore[union-attr]
    words = page.get_text("words") or []  # type: ignore[union-attr]
    blocks = page.get_text("blocks") or []  # type: ignore[union-attr]
    text_blocks = sum(
        1
        for block in blocks
        if len(block) > 6 and block[6] == 0 and str(block[4]).strip()
    )
    image_infos = page.get_image_info(xrefs=True) or []  # type: ignore[union-attr]
    rectangles: list[tuple[float, float, float, float]] = []
    largest_ratio = 0.0
    for info in image_infos:
        bbox = info.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        clipped = _clip_rectangle(tuple(float(value) for value in bbox), width, height)
        if clipped is None:
            continue
        rectangles.append(clipped)
        x0, y0, x1, y1 = clipped
        largest_ratio = max(largest_ratio, ((x1 - x0) * (y1 - y0)) / page_area)
    coverage = min(1.0, _rectangle_union_area(rectangles) / page_area)
    text_chars = sum(not character.isspace() for character in text)
    classification = classify_page(
        text_chars=text_chars,
        words=len(words),
        image_count=len(image_infos),
        image_coverage_ratio=coverage,
        largest_image_coverage_ratio=largest_ratio,
        settings=settings,
    )
    return PdfPageAnalysis(
        page_number=page_number,
        width=width,
        height=height,
        rotation=int(page.rotation),  # type: ignore[union-attr]
        direct_text_char_count=text_chars,
        direct_word_count=len(words),
        text_block_count=text_blocks,
        image_count=len(image_infos),
        estimated_image_coverage_ratio=round(coverage, 6),
        has_large_full_page_image=(
            largest_ratio >= settings.full_page_image_coverage_threshold
        ),
        has_extractable_text=bool(text.strip()),
        classification=classification,
    )


def _clip_rectangle(
    rectangle: tuple[float, float, float, float], width: float, height: float
) -> tuple[float, float, float, float] | None:
    x0, y0, x1, y1 = rectangle
    left, right = sorted((max(0.0, x0), min(width, x1)))
    top, bottom = sorted((max(0.0, y0), min(height, y1)))
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def _rectangle_union_area(rectangles: list[tuple[float, float, float, float]]) -> float:
    if not rectangles:
        return 0.0
    xs = sorted({value for rectangle in rectangles for value in (rectangle[0], rectangle[2])})
    area = 0.0
    for left, right in zip(xs, xs[1:]):
        if right <= left:
            continue
        intervals = sorted(
            (top, bottom)
            for x0, top, x1, bottom in rectangles
            if x0 < right and x1 > left
        )
        covered = 0.0
        current_start: float | None = None
        current_end: float | None = None
        for start, end in intervals:
            if current_start is None:
                current_start, current_end = start, end
            elif start <= current_end:  # type: ignore[operator]
                current_end = max(current_end, end)  # type: ignore[arg-type]
            else:
                covered += current_end - current_start  # type: ignore[operator]
                current_start, current_end = start, end
        if current_start is not None and current_end is not None:
            covered += current_end - current_start
        area += (right - left) * covered
    return area


def _reconcile_pages(
    pages: list[PdfPageAnalysis], page_count: int
) -> tuple[PdfPageAnalysis, ...]:
    return reconcile_page_ledger(
        pages,
        page_count,
        page_number=lambda page: page.page_number,
        failure_record=lambda number, reason: PdfPageAnalysis(
                page_number=number,
                width=0,
                height=0,
                rotation=0,
                direct_text_char_count=0,
                direct_word_count=0,
                text_block_count=0,
                image_count=0,
                estimated_image_coverage_ratio=0,
                has_large_full_page_image=False,
                has_extractable_text=False,
                classification=PdfClassification.FAILED,
                errors=(reason,),
            ),
    ).records
