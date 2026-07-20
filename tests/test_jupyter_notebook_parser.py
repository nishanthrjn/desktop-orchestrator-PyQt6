from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.infrastructure.jupyter_extractor.notebook_parser import (
    NotebookParseError, NotebookParser,
)


class NotebookParserTests(unittest.TestCase):
    def test_parses_valid_notebook_without_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "valid.ipynb"
            path.write_text(json.dumps({
                "nbformat": 4, "nbformat_minor": 5, "metadata": {},
                "cells": [{"id": "valid-cell", "cell_type": "markdown", "metadata": {}, "source": ["# Hi\n"]}],
            }), encoding="utf-8")
            result = NotebookParser().parse(path)
            self.assertEqual(result["cells"][0]["cell_type"], "markdown")

    def test_rejects_invalid_json_and_structure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.ipynb"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(NotebookParseError):
                NotebookParser().parse(path)
            path.write_text(json.dumps({"nbformat": 4, "metadata": {}, "cells": "bad"}),
                            encoding="utf-8")
            with self.assertRaises(NotebookParseError):
                NotebookParser().parse(path)


if __name__ == "__main__":
    unittest.main()
