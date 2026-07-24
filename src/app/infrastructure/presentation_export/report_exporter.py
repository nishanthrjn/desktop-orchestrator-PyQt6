"""Atomic JSON reports for presentation conversion."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from datetime import datetime
from pathlib import Path

from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.domain.presentation_export_models import PresentationBatchResult


class PresentationReportExporter:
    def __init__(self, writer: AtomicFileWriter | None = None) -> None:
        self._writer = writer or AtomicFileWriter()

    def export(self, result: object, destination: Path) -> Path:
        payload = _batch_payload(result) if isinstance(result, PresentationBatchResult) else _jsonable(result)
        return self._writer.write_json(destination, payload)


def _batch_payload(result: PresentationBatchResult) -> dict[str, object]:
    return {
        "job_id": result.job_id,
        "backend": _jsonable(result.backend),
        "destination": str(result.request.destination),
        "options": _jsonable(result.request.options),
        "started_at": result.started_at.isoformat(),
        "ended_at": result.ended_at.isoformat(),
        "elapsed_seconds": max(0.0, (result.ended_at - result.started_at).total_seconds()),
        "total_presentations": len(result.results),
        "successful_presentations": result.successful_presentations,
        "warning_presentations": result.warning_presentations,
        "failed_presentations": result.failed_presentations,
        "cancelled": result.cancelled,
        "results": _jsonable(result.results),
        "log_file": str(result.log_file),
    }


def _jsonable(value: object) -> object:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        return {item.name: _jsonable(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    return value
