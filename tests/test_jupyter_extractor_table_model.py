from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.presentation.models.jupyter_extractor_table_model import JupyterExtractorTableModel


class JupyterExtractorTableModelTests(unittest.TestCase):
    def test_prevents_duplicate_notebook_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "same.ipynb"
            path.write_text(json.dumps({
                "nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []
            }), encoding="utf-8")
            model = JupyterExtractorTableModel()
            added = model.add_paths((path, path.resolve()))
            self.assertEqual(len(added), 1)
            self.assertEqual(model.rowCount(), 1)


if __name__ == "__main__":
    unittest.main()
