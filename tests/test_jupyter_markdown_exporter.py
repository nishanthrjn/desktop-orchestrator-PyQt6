from __future__ import annotations

import base64
import io
import json
import logging
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from app.application.services.jupyter_extractor_config import JupyterExtractorConfig
from app.application.services.jupyter_notebook_analyzer import JupyterNotebookAnalyzer
from app.domain.jupyter_extractor_models import NotebookSource
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.jupyter_extractor.markdown_exporter import NotebookMarkdownExporter
from app.infrastructure.jupyter_extractor.notebook_parser import NotebookParser


def _png_base64() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class NotebookMarkdownExporterTests(unittest.TestCase):
    def test_extracts_markdown_code_stream_error_image_and_linked_asset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "diagram.png").write_bytes(base64.b64decode(_png_base64()))
            path = root / "lesson.ipynb"
            payload = {
                "nbformat": 4, "nbformat_minor": 5,
                "metadata": {"kernelspec": {
                    "language": "python", "name": "python3", "display_name": "Python 3"
                }},
                "cells": [
                    {"id": "markdown-cell", "cell_type": "markdown", "metadata": {},
                     "source": "# Topic\n\n![Diagram](diagram.png)"},
                    {"id": "code-cell", "cell_type": "code", "metadata": {}, "execution_count": 7,
                     "source": "print('hello')",
                     "outputs": [
                         {"output_type": "stream", "name": "stdout", "text": "hello\n"},
                         {"output_type": "display_data", "metadata": {},
                          "data": {"image/png": _png_base64(), "text/plain": "<image>"}},
                         {"output_type": "error", "ename": "ValueError", "evalue": "bad",
                          "traceback": ["ValueError: bad"]},
                     ]},
                ],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            stat = path.stat()
            source = NotebookSource(path, stat.st_size, stat.st_mtime_ns)
            config = JupyterExtractorConfig()
            notebook = NotebookParser().parse(path)
            analysis = JupyterNotebookAnalyzer().analyze(source, notebook, config)
            md_path = root / "out" / "notebooks_markdown" / "01_lesson.md"
            assets = root / "out" / "assets" / "01_lesson"
            markdown, cells, extracted, _ = NotebookMarkdownExporter(
                AtomicFileWriter(), logging.getLogger("test.jupyter")
            ).export(analysis, md_path, assets, config,
                     is_cancelled=lambda: False, on_cell=lambda current, total: None)
            self.assertIn("```python", markdown)
            self.assertIn("hello", markdown)
            self.assertIn("Notebook error output", markdown)
            self.assertIn("../assets/01_lesson/", markdown)
            self.assertEqual(len(cells), 2)
            self.assertEqual(len(extracted), 2)
            self.assertEqual(len(list(assets.iterdir())), 2)

    def test_skips_hidden_and_empty_cells(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hidden.ipynb"
            path.write_text(json.dumps({
                "nbformat": 4, "nbformat_minor": 5, "metadata": {},
                "cells": [
                    {"id": "hidden-cell", "cell_type": "markdown", "metadata": {"tags": ["hide-cell"]},
                     "source": "secret"},
                    {"id": "empty-cell", "cell_type": "markdown", "metadata": {}, "source": ""},
                ],
            }), encoding="utf-8")
            stat = path.stat()
            source = NotebookSource(path, stat.st_size, stat.st_mtime_ns)
            config = JupyterExtractorConfig()
            analysis = JupyterNotebookAnalyzer().analyze(
                source, NotebookParser().parse(path), config
            )
            markdown, cells, _, _ = NotebookMarkdownExporter(
                AtomicFileWriter(), logging.getLogger("test.jupyter")
            ).export(analysis, Path(directory) / "out.md", Path(directory) / "assets",
                     config, is_cancelled=lambda: False,
                     on_cell=lambda current, total: None)
            self.assertNotIn("secret", markdown)
            self.assertTrue(all(cell.status == "skipped" for cell in cells))


if __name__ == "__main__":
    unittest.main()
