"""Safe PPTX validation without executing macros or embedded content."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from app.domain.presentation_export_models import PresentationSource

_SLIDE = re.compile(r"^ppt/slides/slide\d+\.xml$", re.IGNORECASE)


def validate_pptx(path: Path) -> PresentationSource:
    resolved = path.resolve()
    if resolved.suffix.lower() != ".pptx" or not resolved.is_file():
        raise ValueError("Select an existing .pptx file.")
    try:
        with zipfile.ZipFile(resolved) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names or "ppt/presentation.xml" not in names:
                raise ValueError("The file is not a valid PowerPoint presentation.")
            slide_count = sum(bool(_SLIDE.match(name)) for name in names)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"Cannot read PowerPoint presentation: {exc}") from exc
    stat = resolved.stat()
    return PresentationSource(
        resolved, stat.st_size, stat.st_mtime_ns, slide_count or None
    )

