"""Collision-safe planning for a notebook extraction batch."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.application.services.pdf_export_file_naming import canonical_path_key, is_path_within
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError
from app.domain.jupyter_extractor_models import NotebookSource
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter

_MARKER = ".jupyter-extractor-batch.json"


@dataclass(frozen=True, slots=True)
class PlannedNotebookBatch:
    output_root: Path
    markdown_dir: Path
    assets_dir: Path
    reports_dir: Path


class JupyterOutputPlanner:
    def plan(self, sources: tuple[NotebookSource, ...], destination: Path,
             folder_name: str, policy: PdfExportOverwritePolicy) -> PlannedNotebookBatch:
        destination = destination.resolve()
        candidate = destination / folder_name
        if policy == PdfExportOverwritePolicy.UNIQUE_FOLDER:
            suffix = 2
            base = candidate
            while candidate.exists():
                candidate = destination / f"{base.name}_{suffix}"
                suffix += 1
        elif candidate.exists() and not self._owned_by(candidate, sources):
            raise DomainError(f"Existing output folder is not owned by this notebook batch: {candidate}")
        if not is_path_within(candidate, destination):
            raise DomainError(f"Unsafe notebook output path: {candidate}")
        return PlannedNotebookBatch(
            candidate, candidate / "notebooks_markdown",
            candidate / "assets", candidate / "reports",
        )

    def mark_owned(self, plan: PlannedNotebookBatch,
                   sources: tuple[NotebookSource, ...]) -> None:
        payload = {"source_keys": sorted(canonical_path_key(item.path) for item in sources)}
        AtomicFileWriter().write_json(plan.output_root / _MARKER, payload)

    @staticmethod
    def _owned_by(directory: Path, sources: tuple[NotebookSource, ...]) -> bool:
        marker = directory / _MARKER
        if not marker.is_file():
            return False
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return payload.get("source_keys") == sorted(
            canonical_path_key(item.path) for item in sources
        )

