"""Local filesystem gateway with Windows-friendly path handling."""

from __future__ import annotations

import os
import shutil
import stat as stat_module
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator, TextIO


@dataclass(frozen=True, slots=True)
class DiscoveredFile:
    """Filesystem walk result used by infrastructure services."""

    path: Path
    is_skipped: bool = False
    skip_reason: str | None = None


class LocalFileSystem:
    """Filesystem adapter used by the application and infrastructure layers."""

    def exists(self, path: Path) -> bool:
        return os.path.exists(self.windows_api_path(path))

    def is_dir(self, path: Path) -> bool:
        return os.path.isdir(self.windows_api_path(path))

    def is_file(self, path: Path) -> bool:
        return os.path.isfile(self.windows_api_path(path))

    def mkdir(self, path: Path) -> None:
        os.makedirs(self.windows_api_path(path), exist_ok=True)

    def resolve(self, path: Path) -> Path:
        normalized = os.path.abspath(str(path))
        return Path(normalized)

    def nearest_existing_ancestor(self, path: Path) -> Path | None:
        candidate = self.resolve(path)
        for current in (candidate, *candidate.parents):
            if self.exists(current):
                return current
        return None

    def stat(self, path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        return os.stat(self.windows_api_path(path), follow_symlinks=follow_symlinks)

    def open_binary(self, path: Path, mode: str) -> BinaryIO:
        return open(self.windows_api_path(path), mode)

    def open_text(self, path: Path, mode: str, encoding: str = "utf-8") -> TextIO:
        return open(self.windows_api_path(path), mode, encoding=encoding)

    def remove_file(self, path: Path, *, missing_ok: bool = False) -> None:
        try:
            os.remove(self.windows_api_path(path))
        except FileNotFoundError:
            if not missing_ok:
                raise

    def replace_file(self, source: Path, destination: Path) -> None:
        os.replace(self.windows_api_path(source), self.windows_api_path(destination))

    def copy_stat(self, source: Path, destination: Path) -> None:
        shutil.copystat(self.windows_api_path(source), self.windows_api_path(destination), follow_symlinks=False)

    def walk_files(self, root: Path) -> Iterator[DiscoveredFile]:
        resolved_root = self.resolve(root)
        if not self.exists(resolved_root):
            return

        stack = [resolved_root]
        while stack:
            current = stack.pop()
            try:
                with os.scandir(self.windows_api_path(current)) as entries:
                    for entry in entries:
                        path = current / entry.name
                        try:
                            if self._is_reparse_point(entry):
                                if entry.is_file(follow_symlinks=False):
                                    yield DiscoveredFile(path=path, is_skipped=True, skip_reason="Skipped symbolic link or junction.")
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                stack.append(path)
                                continue
                            if entry.is_file(follow_symlinks=False):
                                yield DiscoveredFile(path=path)
                        except OSError:
                            yield DiscoveredFile(path=path, is_skipped=True, skip_reason="Skipped unreadable filesystem entry.")
            except OSError:
                yield DiscoveredFile(path=current, is_skipped=True, skip_reason="Skipped unreadable folder.")

    @staticmethod
    def windows_api_path(path: Path) -> str:
        value = os.path.normpath(str(path))
        if os.name != "nt" or not value:
            return value
        if value.startswith("\\?\\"):
            return value
        if value.startswith("\\\\"):
            return "\\?\\UNC\\" + value.lstrip("\\")
        if len(value) >= 248:
            return "\\?\\" + value
        return value

    @staticmethod
    def _is_reparse_point(entry: os.DirEntry[str]) -> bool:
        try:
            if entry.is_symlink():
                return True
            stat_result = entry.stat(follow_symlinks=False)
        except OSError:
            return False
        attributes = getattr(stat_result, "st_file_attributes", 0)
        return bool(attributes & stat_module.FILE_ATTRIBUTE_REPARSE_POINT) if hasattr(stat_module, "FILE_ATTRIBUTE_REPARSE_POINT") else False
