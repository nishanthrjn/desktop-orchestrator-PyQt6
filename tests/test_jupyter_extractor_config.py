from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.application.services.jupyter_extractor_config import (
    JupyterExtractorConfigError, NotebookChunkingSettings,
    NotebookOutputSettings, load_config,
)


class JupyterExtractorConfigTests(unittest.TestCase):
    def test_defaults_match_product_defaults(self) -> None:
        config = load_config(Path(__file__).parent / "missing.yml") if False else None
        output = NotebookOutputSettings()
        self.assertTrue(output.separate_markdown)
        self.assertTrue(output.combined_markdown)
        self.assertFalse(output.jsonl_chunks)

    def test_rejects_overlap_at_or_above_size(self) -> None:
        with self.assertRaises(JupyterExtractorConfigError):
            NotebookChunkingSettings(chunk_size_chars=100, chunk_overlap_chars=100)

    def test_rejects_unsafe_output_folder(self) -> None:
        with self.assertRaises(JupyterExtractorConfigError):
            NotebookOutputSettings(output_folder_name="../escape")

    def test_safe_yaml_and_unknown_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yml"
            path.write_text(
                "jupyter_extractor:\n  output:\n    jsonl_chunks: true\n"
                "  chunking:\n    enabled: true\n", encoding="utf-8"
            )
            config = load_config(path)
            self.assertTrue(config.output.jsonl_chunks)
            self.assertTrue(config.chunking.enabled)
            path.write_text("jupyter_extractor:\n  command: calc.exe\n", encoding="utf-8")
            with self.assertRaises(JupyterExtractorConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()

