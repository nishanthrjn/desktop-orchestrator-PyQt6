"""Source-owned, collision-safe presentation output planning."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.application.services.pdf_export_file_naming import (
    canonical_path_key, is_path_within, sanitize_pdf_stem,
)
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError
from app.domain.presentation_export_models import PresentationSource
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter

_MARKER = ".pptx-export-source.json"


@dataclass(frozen=True, slots=True)
class PlannedPresentationOutput:
    source: PresentationSource
    safe_stem: str
    root: Path

    @property
    def pdf_dir(self) -> Path:
        return self.root / "pdf"

    @property
    def images_destination(self) -> Path:
        return self.root / "images"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"


class PresentationOutputPlanner:
    def plan(self, sources: tuple[PresentationSource, ...], destination: Path,
             policy: PdfExportOverwritePolicy) -> tuple[PlannedPresentationOutput, ...]:
        destination = destination.resolve()
        allocated: set[str] = set()
        results: list[PlannedPresentationOutput] = []
        for source in sources:
            stem = sanitize_pdf_stem(source.path.name)
            suffix = 1
            while True:
                root = destination / (stem if suffix == 1 else f"{stem}_{suffix}")
                key = canonical_path_key(root)
                foreign = root.exists() and not self._owned_by(root, source.path)
                unique_conflict = policy == PdfExportOverwritePolicy.UNIQUE_FOLDER and root.exists()
                if key not in allocated and not foreign and not unique_conflict:
                    break
                suffix += 1
            if not is_path_within(root, destination):
                raise DomainError(f"Unsafe presentation output path: {root}")
            allocated.add(key)
            results.append(PlannedPresentationOutput(source, stem, root))
        return tuple(results)

    def mark_owned(self, plan: PlannedPresentationOutput) -> None:
        plan.root.mkdir(parents=True, exist_ok=True)
        AtomicFileWriter().write_json(plan.root / _MARKER, {
            "source_path": str(plan.source.path.resolve()),
            "source_key": canonical_path_key(plan.source.path),
        })

    @staticmethod
    def _owned_by(root: Path, source: Path) -> bool:
        marker = root / _MARKER
        try:
            return json.loads(marker.read_text(encoding="utf-8")).get(
                "source_key"
            ) == canonical_path_key(source)
        except (OSError, ValueError):
            return False

