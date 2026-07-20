from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QApplication

from app.domain.jupyter_extractor_models import (
    BatchNotebookExtractionResult, NotebookDocumentResult, NotebookStatus,
)
from app.presentation.widgets.jupyter_notebook_extractor_widget import (
    JupyterNotebookExtractorWidget,
)


class FakeUseCase:
    def execute(self, request: object, on_event: object) -> BatchNotebookExtractionResult:
        now = datetime.now(timezone.utc).isoformat()
        return BatchNotebookExtractionResult(
            "test", NotebookStatus.COMPLETED, request.operation, now, now,
            None, Path("job.log"),
            tuple(NotebookDocumentResult(source.path, NotebookStatus.COMPLETED)
                  for source in request.sources),
        )


class FakeCancel:
    def execute(self) -> bool:
        return True


class FakeReporter:
    def export(self, result: object, path: Path) -> Path:
        return path


class JupyterExtractorWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_analyze_runs_on_worker_and_duplicate_add_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lesson.ipynb"
            path.write_text(json.dumps({
                "nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []
            }), encoding="utf-8")
            widget = JupyterNotebookExtractorWidget(
                run_use_case=FakeUseCase(), cancel_active_operation=FakeCancel(),
                report_exporter=FakeReporter(),
                logger=__import__("logging").getLogger("test.jupyter.widget"),
            )
            widget._add_paths((path, path))
            self.assertEqual(widget._model.rowCount(), 1)
            widget.analyze_button.click()
            self.assertTrue(self._wait_until(lambda: not widget.is_busy))
            self.assertIsNotNone(widget._last_result)
            widget.close()
            widget.deleteLater()
            self.app.processEvents()

    @classmethod
    def _wait_until(cls, predicate: object, timeout_seconds: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            cls.app.processEvents()
            if predicate():
                return True
            QThread.msleep(5)
        return bool(predicate())


if __name__ == "__main__":
    unittest.main()
