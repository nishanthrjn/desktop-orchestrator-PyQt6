"""Local filesystem gateway with Windows-friendly path handling."""

from __future__ import annotations

import ctypes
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

    def allocation_unit_size(self, path: Path) -> int | None:
        """Return the allocation unit size for the volume that contains path."""
        if os.name == "nt":
            return self._windows_allocation_unit_size(path)
        try:
            statvfs = os.statvfs(self.windows_api_path(path))
        except OSError:
            return None
        block_size = getattr(statvfs, "f_frsize", 0) or getattr(statvfs, "f_bsize", 0)
        return int(block_size) if block_size > 0 else None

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
        if value.startswith("\\\\?\\"):
            return value
        if value.startswith("\\\\"):
            return "\\\\?\\UNC\\" + value.lstrip("\\")
        if len(value) >= 248:
            return "\\\\?\\" + value
        return value

    def _windows_allocation_unit_size(self, path: Path) -> int | None:
        root = self._windows_volume_root(path)
        if root is None:
            return None
        sectors_per_cluster = ctypes.c_ulong()
        bytes_per_sector = ctypes.c_ulong()
        free_clusters = ctypes.c_ulong()
        total_clusters = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetDiskFreeSpaceW(
            ctypes.c_wchar_p(root),
            ctypes.byref(sectors_per_cluster),
            ctypes.byref(bytes_per_sector),
            ctypes.byref(free_clusters),
            ctypes.byref(total_clusters),
        )
        if not ok:
            return None
        allocation_unit = int(sectors_per_cluster.value * bytes_per_sector.value)
        return allocation_unit if allocation_unit > 0 else None

    def _windows_volume_root(self, path: Path) -> str | None:
        resolved = str(self.resolve(path))
        if resolved.startswith("\\\\?\\UNC\\"):
            unc_value = "\\\\" + resolved[8:]
            drive, _ = os.path.splitdrive(unc_value)
        elif resolved.startswith("\\\\?\\"):
            drive, _ = os.path.splitdrive(resolved[4:])
        else:
            drive, _ = os.path.splitdrive(resolved)
        if not drive:
            return None
        return drive.rstrip("\\") + "\\"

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
