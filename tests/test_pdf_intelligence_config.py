from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.application.services.pdf_intelligence_config import (
    ChunkingSettings,
    PdfIntelligenceConfigError,
    ScreenshotSettings,
    load_config,
)
from app.domain.pdf_intelligence_models import VisualArchiveMode


class PdfIntelligenceConfigTests(unittest.TestCase):
    def test_rejects_invalid_dpi_and_chunk_overlap(self) -> None:
        with self.assertRaises(PdfIntelligenceConfigError):
            ScreenshotSettings(dpi=100)
        with self.assertRaises(PdfIntelligenceConfigError):
            ChunkingSettings(chunk_size_chars=100, chunk_overlap_chars=100)

    def test_loads_nested_safe_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text(
                """
pdf_intelligence:
  output:
    markdown: true
    metadata_json: true
    jsonl_chunks: true
    extracted_images: true
    csv_tables: true
    retain_original_pdf: false
  screenshots:
    mode: all_pages
    dpi: 300
  safety:
    overwrite_policy: create_unique_folder
    local_processing_only: true
""",
                encoding="utf-8",
            )
            config = load_config(path)
            self.assertEqual(config.screenshots.mode, VisualArchiveMode.ALL_PAGES)
            self.assertEqual(config.screenshots.dpi, 300)
            self.assertTrue(config.output.jsonl_chunks)

    def test_rejects_command_like_ocr_language(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text(
                "ocr:\n  languages: \"eng; calc.exe\"\n", encoding="utf-8"
            )
            with self.assertRaises(PdfIntelligenceConfigError):
                load_config(path)

    def test_rejects_string_boolean(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text(
                'output:\n  markdown: "false"\n  metadata_json: true\n',
                encoding="utf-8",
            )
            with self.assertRaises(PdfIntelligenceConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
