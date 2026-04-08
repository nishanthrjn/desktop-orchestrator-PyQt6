"""Destination indexing helpers for duplicate detection."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from app.domain.models import FileEntry


class DuplicateCandidateIndex:
    """Index destination files by size and relative path for staged matching."""

    def __init__(self) -> None:
        self._by_size: dict[int, list[FileEntry]] = defaultdict(list)
        self._by_relative_path: dict[Path, FileEntry] = {}
        self._total_files = 0

    @property
    def total_files(self) -> int:
        return self._total_files

    def add(self, entry: FileEntry) -> None:
        self._by_size[entry.size].append(entry)
        self._by_relative_path[entry.relative_path] = entry
        self._total_files += 1

    def by_size(self, size: int) -> tuple[FileEntry, ...]:
        return tuple(self._by_size.get(size, ()))

    def by_relative_path(self, relative_path: Path) -> FileEntry | None:
        return self._by_relative_path.get(relative_path)
