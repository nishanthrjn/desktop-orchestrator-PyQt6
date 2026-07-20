from __future__ import annotations

import json
import logging
import tempfile
import unittest
from pathlib import Path

from app.application.services.jupyter_extraction_service import JupyterExtractionService
from app.application.services.jupyter_extractor_config import (
    JupyterExtractorConfig, NotebookChunkingSettings, NotebookOutputSettings,
)
from app.application.services.jupyter_notebook_analyzer import JupyterNotebookAnalyzer
from app.application.services.jupyter_output_planner import JupyterOutputPlanner
from app.domain.jupyter_extractor_models import (
    NotebookExtractionRequest, NotebookOperation, NotebookSource, NotebookStatus,
)
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.jupyter_extractor.markdown_exporter import NotebookMarkdownExporter
from app.infrastructure.jupyter_extractor.notebook_parser import NotebookParser
from app.infrastructure.jupyter_extractor.report_exporter import NotebookExtractionReportExporter
from app.infrastructure.logging.operation_log_writer import OperationLogWriter


def _source(path: Path) -> NotebookSource:
    stat = path.stat()
    return NotebookSource(path, stat.st_size, stat.st_mtime_ns)


class JupyterExtractionServiceTests(unittest.TestCase):
    def _service(self) -> JupyterExtractionService:
        logger = logging.getLogger("test.jupyter.service")
        writer = AtomicFileWriter()
        return JupyterExtractionService(
            parser=NotebookParser(), analyzer=JupyterNotebookAnalyzer(),
            markdown_exporter=NotebookMarkdownExporter(writer, logger),
            output_planner=JupyterOutputPlanner(),
            report_exporter=NotebookExtractionReportExporter(writer),
            writer=writer, log_writer=OperationLogWriter(LocalFileSystem()),
            logger=logger,
        )

    def test_multiple_notebooks_continue_after_corrupt_and_generate_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out"
            output.mkdir()
            good1 = root / "one.ipynb"
            bad = root / "bad.ipynb"
            good2 = root / "two.ipynb"
            for path, heading in ((good1, "One"), (good2, "Two")):
                path.write_text(json.dumps({
                    "nbformat": 4, "nbformat_minor": 5, "metadata": {},
                    "cells": [{"id": f"{heading.lower()}-cell", "cell_type": "markdown", "metadata": {},
                               "source": f"# {heading}\nStudy text"}],
                }), encoding="utf-8")
            bad.write_text("{bad", encoding="utf-8")
            config = JupyterExtractorConfig(
                output=NotebookOutputSettings(jsonl_chunks=True),
                chunking=NotebookChunkingSettings(enabled=True),
            )
            result = self._service().run(
                NotebookExtractionRequest(
                    (_source(good1), _source(bad), _source(good2)),
                    output, config, NotebookOperation.EXTRACT,
                ),
                job_id="test", log_file=root / "job.log",
                on_event=lambda event: None, is_cancelled=lambda: False,
            )
            self.assertEqual(result.status, NotebookStatus.COMPLETED_WITH_WARNINGS)
            self.assertEqual(result.notebooks[1].status, NotebookStatus.FAILED)
            package = result.output_folder
            self.assertTrue((package / "00_README.md").is_file())
            self.assertTrue((package / "ALL_NOTEBOOKS_COMBINED.md").is_file())
            self.assertEqual(len(list((package / "notebooks_markdown").glob("*.md"))), 2)
            self.assertTrue((package / "metadata.json").is_file())
            self.assertTrue((package / "chunks.jsonl").is_file())
            self.assertTrue((package / "reports" / "extraction_report.json").is_file())
            combined = (package / "ALL_NOTEBOOKS_COMBINED.md").read_text(encoding="utf-8")
            self.assertIn("## 01_one", combined)
            self.assertIn("## 03_two", combined)

    def test_analyze_only_writes_no_output_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            notebook = root / "one.ipynb"
            notebook.write_text(json.dumps({
                "nbformat": 4, "nbformat_minor": 5, "metadata": {},
                "cells": [{"id": "text-cell", "cell_type": "markdown", "metadata": {}, "source": "Text"}],
            }), encoding="utf-8")
            output = root / "out"
            output.mkdir()
            result = self._service().run(
                NotebookExtractionRequest((_source(notebook),), output,
                                          JupyterExtractorConfig(),
                                          NotebookOperation.ANALYZE),
                job_id="test", log_file=root / "job.log",
                on_event=lambda event: None, is_cancelled=lambda: False,
            )
            self.assertIsNone(result.output_folder)
            self.assertEqual(list(output.iterdir()), [])

    def test_cancellation_marks_remaining_notebooks_and_writes_no_analyze_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = []
            for index in range(2):
                path = root / f"{index}.ipynb"
                path.write_text(json.dumps({
                    "nbformat": 4, "nbformat_minor": 5, "metadata": {},
                    "cells": [{"id": f"cell-{index}", "cell_type": "markdown",
                               "metadata": {}, "source": "Text"}],
                }), encoding="utf-8")
                paths.append(path)
            result = self._service().run(
                NotebookExtractionRequest(
                    tuple(_source(path) for path in paths), None,
                    JupyterExtractorConfig(), NotebookOperation.ANALYZE,
                ),
                job_id="cancel", log_file=root / "job.log",
                on_event=lambda event: None, is_cancelled=lambda: True,
            )
            self.assertTrue(result.cancelled)
            self.assertEqual(result.status, NotebookStatus.CANCELLED)
            self.assertTrue(all(
                item.status == NotebookStatus.CANCELLED for item in result.notebooks
            ))


if __name__ == "__main__":
    unittest.main()
