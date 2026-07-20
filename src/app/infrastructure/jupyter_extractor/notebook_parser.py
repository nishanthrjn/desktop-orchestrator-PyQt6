"""Read and validate notebooks without importing execution facilities."""

from __future__ import annotations

import json
from pathlib import Path


class NotebookParseError(ValueError):
    pass


class NotebookParser:
    def parse(self, path: Path) -> dict:
        try:
            with path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise NotebookParseError(f"Cannot parse {path.name}: {exc}") from exc
        self._validate_structure(raw)
        try:
            import nbformat
        except ImportError:
            return raw
        try:
            notebook = nbformat.from_dict(raw)
            nbformat.validate(notebook)
            return dict(notebook)
        except Exception as exc:
            raise NotebookParseError(f"Invalid notebook schema in {path.name}: {exc}") from exc

    @staticmethod
    def _validate_structure(raw: object) -> None:
        if not isinstance(raw, dict):
            raise NotebookParseError("Notebook root must be a JSON object.")
        if type(raw.get("nbformat")) is not int or raw["nbformat"] < 1:
            raise NotebookParseError("Notebook has an invalid or missing nbformat version.")
        if not isinstance(raw.get("metadata"), dict):
            raise NotebookParseError("Notebook metadata must be an object.")
        cells = raw.get("cells")
        if not isinstance(cells, list):
            raise NotebookParseError("Notebook cells must be an array.")
        for index, cell in enumerate(cells, start=1):
            if not isinstance(cell, dict):
                raise NotebookParseError(f"Cell {index} must be an object.")
            if cell.get("cell_type") not in {"markdown", "code", "raw"}:
                raise NotebookParseError(f"Cell {index} has an unsupported cell_type.")
            if not isinstance(cell.get("metadata", {}), dict):
                raise NotebookParseError(f"Cell {index} metadata must be an object.")
            source = cell.get("source", "")
            if not isinstance(source, (str, list)) or (
                isinstance(source, list) and not all(isinstance(item, str) for item in source)
            ):
                raise NotebookParseError(f"Cell {index} source must be text.")
            if cell.get("cell_type") == "code" and not isinstance(cell.get("outputs", []), list):
                raise NotebookParseError(f"Cell {index} outputs must be an array.")

