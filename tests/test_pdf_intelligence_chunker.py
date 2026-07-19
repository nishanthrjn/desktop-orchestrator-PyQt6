from __future__ import annotations

import unittest

from app.application.services.pdf_intelligence_chunker import build_chunks
from app.application.services.pdf_intelligence_config import ChunkingSettings
from app.domain.pdf_intelligence_models import PdfClassification, PdfPageAnalysis


class PdfIntelligenceChunkerTests(unittest.TestCase):
    def test_deterministic_chunks_keep_page_provenance(self) -> None:
        page = PdfPageAnalysis(
            page_number=3,
            width=100,
            height=100,
            rotation=0,
            direct_text_char_count=500,
            direct_word_count=80,
            text_block_count=3,
            image_count=0,
            estimated_image_coverage_ratio=0,
            has_large_full_page_image=False,
            has_extractable_text=True,
            classification=PdfClassification.TEXT_BASED,
            extraction_method="direct_text",
        )
        args = dict(
            document_id="doc",
            source_pdf="source.pdf",
            source_pdf_sha256="abc",
            page_texts=("# Heading\n\n" + "word " * 100,),
            pages=(page,),
            settings=ChunkingSettings(
                enabled=True, chunk_size_chars=120, chunk_overlap_chars=20
            ),
            created_at="2026-01-01T00:00:00+00:00",
        )
        first = build_chunks(**args)
        second = build_chunks(**args)
        self.assertGreater(len(first), 1)
        self.assertEqual(first, second)
        self.assertTrue(all(item.page_number_start == 3 for item in first))
        self.assertEqual(first[0].section_title, "Heading")

    def test_can_chunk_across_pages_and_records_page_range(self) -> None:
        pages = tuple(
            PdfPageAnalysis(
                page_number=number,
                width=100,
                height=100,
                rotation=0,
                direct_text_char_count=80,
                direct_word_count=20,
                text_block_count=1,
                image_count=0,
                estimated_image_coverage_ratio=0,
                has_large_full_page_image=False,
                has_extractable_text=True,
                classification=PdfClassification.TEXT_BASED,
                extraction_method="direct_text",
            )
            for number in (1, 2)
        )
        chunks = build_chunks(
            document_id="doc",
            source_pdf="source.pdf",
            source_pdf_sha256="abc",
            page_texts=("A" * 60, "B" * 60),
            pages=pages,
            settings=ChunkingSettings(
                enabled=True,
                chunk_size_chars=100,
                chunk_overlap_chars=20,
                split_by_page=False,
            ),
            created_at="2026-01-01T00:00:00+00:00",
        )
        self.assertTrue(any(chunk.page_number_end == 2 for chunk in chunks))
        self.assertTrue(any(chunk.page_number_start == 1 for chunk in chunks))


if __name__ == "__main__":
    unittest.main()
