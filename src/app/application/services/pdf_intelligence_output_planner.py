"""Safe source-owned output package planning."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.application.services.pdf_export_file_naming import (
    canonical_path_key,
    is_path_within,
    sanitize_pdf_stem,
)
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError
from app.domain.pdf_export_models import PdfDocumentInfo

_MARKER = ".pdf-intelligence-source.json"


@dataclass(frozen=True, slots=True)
class PlannedIntelligenceOutput:
    source: PdfDocumentInfo
    sanitized_stem: str
    output_directory: Path


class PdfIntelligenceOutputPlanner:
    def plan(
        self,
        sources: tuple[PdfDocumentInfo, ...],
        destination: Path,
        policy: PdfExportOverwritePolicy,
    ) -> tuple[PlannedIntelligenceOutput, ...]:
        root = destination.resolve()
        allocated: set[str] = set()
        plans: list[PlannedIntelligenceOutput] = []
        for source in sources:
            stem = sanitize_pdf_stem(source.path.name)
            suffix = 1
            while True:
                folder = root / (stem if suffix == 1 else f"{stem}_{suffix}")
                key = canonical_path_key(folder)
                foreign = _belongs_to_other_source(folder, source.path)
                must_be_unique = policy == PdfExportOverwritePolicy.UNIQUE_FOLDER and folder.exists()
                if key not in allocated and not foreign and not must_be_unique:
                    break
                suffix += 1
            if not is_path_within(folder, root):
                raise DomainError(f"Unsafe output package path: {folder}")
            allocated.add(canonical_path_key(folder))
            plans.append(PlannedIntelligenceOutput(source, stem, folder))
        return tuple(plans)


def ensure_intelligence_source_marker(directory: Path, source: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / _MARKER
    source_key = canonical_path_key(source)
    if marker.exists():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DomainError(f"Cannot validate package ownership: {marker}") from exc
        if payload.get("source_key") != source_key:
            raise DomainError(f"Output package belongs to another PDF: {directory}")
        return
    descriptor, name = tempfile.mkstemp(prefix=f".{_MARKER}-", suffix=".tmp", dir=directory)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(
                {"source_path": str(source.resolve()), "source_key": source_key},
                handle,
                ensure_ascii=False,
                indent=2,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, marker)
    finally:
        temporary.unlink(missing_ok=True)


def _belongs_to_other_source(directory: Path, source: Path) -> bool:
    marker = directory / _MARKER
    if not marker.exists():
        # Existing unmarked directories are not assumed to be ours. This avoids
        # mixing a package with unrelated user content.
        return directory.exists()
    try:
        return json.loads(marker.read_text(encoding="utf-8")).get(
            "source_key"
        ) != canonical_path_key(source)
    except (OSError, ValueError):
        return True
