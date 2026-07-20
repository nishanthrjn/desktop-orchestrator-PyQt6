"""Portable JSON serialization for notebook extraction results."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path

from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.domain.jupyter_extractor_models import NotebookCellAnalysis


class NotebookExtractionReportExporter:
    def __init__(self, writer: AtomicFileWriter | None = None) -> None:
        self._writer = writer or AtomicFileWriter()

    def export(self, result: object, destination: Path) -> Path:
        return self._writer.write_json(destination, _jsonable(result))


def _jsonable(value: object) -> object:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, NotebookCellAnalysis):
        return {
            item.name: _jsonable(getattr(value, item.name))
            for item in fields(value)
            if item.name != "source"
        }
    if is_dataclass(value):
        return {
            item.name: _jsonable(getattr(value, item.name))
            for item in fields(value)
            if item.name != "raw_notebook"
        }
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    return value
