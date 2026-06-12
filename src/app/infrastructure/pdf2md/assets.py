"""Asset resolution and handling for the Markdown merge pipeline.

Supports copy, move, and symlink strategies.  Generates conflict-safe names
when multiple source files contain images with the same filename.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sys
from pathlib import Path


class AssetHandler:
    """Resolve and transfer image assets into a unified output directory."""

    def __init__(
        self,
        output_dir: Path,
        handling: str,
        logger: logging.Logger,
    ) -> None:
        if handling not in ("copy", "move", "symlink"):
            raise ValueError(f"asset handling must be copy, move, or symlink; got {handling!r}")
        self._output_dir = output_dir
        self._handling = handling
        self._logger = logger
        self._used_names: set[str] = set()
        self._src_to_dest: dict[Path, Path] = {}

    @property
    def handled_count(self) -> int:
        return len(self._src_to_dest)

    def resolve(
        self,
        src_link: str,
        source_md: Path,
    ) -> str | None:
        """Return the new relative path for an image asset, or ``None`` on failure.

        `src_link` is the raw ``src`` attribute from the Markdown image tag.
        `source_md` is the Markdown file that contains the image tag.
        """
        if not src_link or src_link.startswith(("http://", "https://", "data:")):
            return None

        candidate = (source_md.parent / src_link).resolve()
        if not candidate.exists():
            self._logger.warning("Missing asset %s (referenced in %s)", candidate, source_md.name)
            return None

        if candidate in self._src_to_dest:
            dest = self._src_to_dest[candidate]
        else:
            safe_name = self._conflict_safe_name(candidate, source_md)
            dest = self._output_dir / safe_name
            self._src_to_dest[candidate] = dest
            self._transfer(candidate, dest)

        return dest.name

    def _conflict_safe_name(self, src: Path, source_md: Path) -> str:
        """Return a filename that does not clash with already-registered names."""
        name = src.name
        if name not in self._used_names:
            self._used_names.add(name)
            return name

        stem_prefix = source_md.stem
        candidate = f"{stem_prefix}_{name}"
        if candidate not in self._used_names:
            self._used_names.add(candidate)
            return candidate

        short_hash = hashlib.md5(str(src).encode()).hexdigest()[:6]
        candidate = f"{short_hash}_{name}"
        if candidate not in self._used_names:
            self._used_names.add(candidate)
            return candidate

        counter = 2
        base = f"{stem_prefix}_{src.stem}"
        while True:
            candidate = f"{base}_{counter}{src.suffix}"
            if candidate not in self._used_names:
                self._used_names.add(candidate)
                return candidate
            counter += 1

    def _transfer(self, src: Path, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            if self._handling == "copy":
                shutil.copy2(src, dest)
            elif self._handling == "move":
                shutil.move(str(src), dest)
            elif self._handling == "symlink":
                if sys.platform == "win32":
                    try:
                        dest.symlink_to(src)
                    except (OSError, NotImplementedError):
                        self._logger.warning(
                            "Symlink not supported on this Windows configuration; "
                            "falling back to copy for %s",
                            src.name,
                        )
                        shutil.copy2(src, dest)
                else:
                    dest.symlink_to(src)
        except OSError as exc:
            self._logger.error("Failed to %s asset %s → %s: %s", self._handling, src, dest, exc)
