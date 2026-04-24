"""Folder metadata inspection for source and destination selections."""

from __future__ import annotations

import os
from pathlib import Path

from app.domain.errors import OperationCancelledError
from app.domain.models import FolderDetails
from app.domain.ports import CancellationCheck, FolderInspectionService

from .local_filesystem import LocalFileSystem


class FolderInspector(FolderInspectionService):
    """Collect aggregate counts and size information for a folder tree."""

    def __init__(self, filesystem: LocalFileSystem) -> None:
        self._filesystem = filesystem

    def inspect(self, root: Path, is_cancelled: CancellationCheck | None = None) -> FolderDetails:
        resolved_root = self._filesystem.resolve(root)
        file_count = 0
        folder_count = 0
        total_size = 0
        unreadable_entries = 0
        stack = [resolved_root]

        while stack:
            self._raise_if_cancelled(is_cancelled)
            current = stack.pop()
            try:
                with os.scandir(self._filesystem.windows_api_path(current)) as entries:
                    for entry in entries:
                        self._raise_if_cancelled(is_cancelled)
                        path = current / entry.name
                        try:
                            if self._filesystem._is_reparse_point(entry):
                                unreadable_entries += 1
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                folder_count += 1
                                stack.append(path)
                                continue
                            if entry.is_file(follow_symlinks=False):
                                file_count += 1
                                total_size += entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            unreadable_entries += 1
            except OSError:
                unreadable_entries += 1

        return FolderDetails(
            path=resolved_root,
            file_count=file_count,
            folder_count=folder_count,
            total_size=total_size,
            unreadable_entries=unreadable_entries,
        )

    @staticmethod
    def _raise_if_cancelled(is_cancelled: CancellationCheck | None) -> None:
        if is_cancelled is not None and is_cancelled():
            raise OperationCancelledError("Folder inspection cancelled.")
