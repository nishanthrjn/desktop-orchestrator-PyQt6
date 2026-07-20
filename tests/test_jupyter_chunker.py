from __future__ import annotations

import unittest
from pathlib import Path

from app.application.services.jupyter_chunker import build_notebook_chunks
from app.application.services.jupyter_extractor_config import NotebookChunkingSettings
from app.domain.jupyter_extractor_models import NotebookAnalysis, NotebookSource


class JupyterChunkerTests(unittest.TestCase):
    def _analysis(self) -> NotebookAnalysis:
        return NotebookAnalysis(
            notebook_id="notebook-id",
            source=NotebookSource(Path("lesson.ipynb"), 1, 1),
            source_sha256="abc123", title="Lesson", language="python",
            cells=(), markdown_cell_count=0, code_cell_count=0,
            raw_cell_count=0, output_cell_count=0, image_output_count=0,
        )

    def test_chunks_are_deterministic_and_keep_cell_provenance(self) -> None:
        settings = NotebookChunkingSettings(
            enabled=True, chunk_size_chars=40, chunk_overlap_chars=5
        )
        cells = ((3, "# Topic\n" + "learning " * 12, ("markdown",), ("image.png",)),)
        first = build_notebook_chunks(self._analysis(), cells, settings,
                                      created_at="2026-01-01T00:00:00+00:00")
        second = build_notebook_chunks(self._analysis(), cells, settings,
                                       created_at="2026-01-01T00:00:00+00:00")
        self.assertEqual(first, second)
        self.assertTrue(first)
        self.assertTrue(all(item.cell_index_start == 3 for item in first))
        self.assertTrue(all(item.text for item in first))

    def test_can_chunk_across_cells(self) -> None:
        settings = NotebookChunkingSettings(
            enabled=True, chunk_size_chars=100, chunk_overlap_chars=10,
            split_by_cells=False,
        )
        chunks = build_notebook_chunks(
            self._analysis(),
            ((2, "alpha", ("markdown",), ()), (5, "beta", ("code",), ())),
            settings,
        )
        self.assertEqual(len(chunks), 1)
        self.assertEqual((chunks[0].cell_index_start, chunks[0].cell_index_end), (2, 5))
        self.assertEqual(chunks[0].content_types, ("code", "markdown"))


if __name__ == "__main__":
    unittest.main()
