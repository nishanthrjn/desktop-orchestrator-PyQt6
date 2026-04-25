"""Immediate child-folder discovery for the selected-folder copy workflow."""

from __future__ import annotations

import os
from pathlib import Path

from app.domain.errors import OperationCancelledError
from app.domain.models import SourceFolderItem
from app.domain.ports import CancellationCheck

from .local_filesystem import LocalFileSystem


class FileSystemFolderDiscoveryService:
    """Enumerate only the immediate child folders under a selected source root."""

    def __init__(self, filesystem: LocalFileSystem) -> None:
        self._filesystem = filesystem

    def load_child_folders(
        self,
        root: Path,
        is_cancelled: CancellationCheck | None = None,
    ) -> tuple[SourceFolderItem, ...]:
        resolved_root = self._filesystem.resolve(root)
        items: list[SourceFolderItem] = []

        with os.scandir(self._filesystem.windows_api_path(resolved_root)) as entries:
            for entry in entries:
                self._raise_if_cancelled(is_cancelled)
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue

                folder_name = entry.name
                absolute_path = resolved_root / folder_name
                items.append(
                    SourceFolderItem(
                        name=folder_name,
                        absolute_path=absolute_path,
                        relative_path=Path(folder_name),
                    )
                )

        return tuple(sorted(items, key=lambda item: item.name.lower()))

    @staticmethod
    def _raise_if_cancelled(is_cancelled: CancellationCheck | None) -> None:
        if is_cancelled is not None and is_cancelled():
            raise OperationCancelledError("Source folder discovery cancelled.")
