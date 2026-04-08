"""Local filesystem gateway with Windows-friendly path handling."""

from __future__ import annotations

import os
from pathlib import Path


class LocalFileSystem:
    """Filesystem adapter used by the application layer."""

    def exists(self, path: Path) -> bool:
        return os.path.exists(self._windows_api_path(path))

    def is_dir(self, path: Path) -> bool:
        return os.path.isdir(self._windows_api_path(path))

    def mkdir(self, path: Path) -> None:
        os.makedirs(self._windows_api_path(path), exist_ok=True)

    def resolve(self, path: Path) -> Path:
        normalized = os.path.abspath(str(path))
        return Path(normalized)

    def nearest_existing_ancestor(self, path: Path) -> Path | None:
        candidate = self.resolve(path)
        for current in (candidate, *candidate.parents):
            if self.exists(current):
                return current
        return None

    @staticmethod
    def _windows_api_path(path: Path) -> str:
        value = os.path.normpath(str(path))
        if os.name != "nt" or not value:
            return value
        if value.startswith("\\\\?\\"):
            return value
        if value.startswith("\\\\"):
            return "\\\\?\\UNC\\" + value.lstrip("\\")
        if len(value) >= 248:
            return "\\\\?\\" + value
        return value
