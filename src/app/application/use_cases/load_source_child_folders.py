"""Use case for listing immediate child folders for selected-folder copy mode."""

from __future__ import annotations

import os
from pathlib import Path

from app.domain.errors import ValidationError
from app.domain.models import SourceFolderItem
from app.domain.ports import CancellationCheck, FileSystemGateway, SourceFolderDiscoveryService


class LoadSourceChildFoldersUseCase:
    """Validate the selected source root and load its immediate child folders."""

    def __init__(
        self,
        filesystem: FileSystemGateway,
        discovery_service: SourceFolderDiscoveryService,
    ) -> None:
        self._filesystem = filesystem
        self._discovery_service = discovery_service

    def execute(
        self,
        source_text: str,
        *,
        is_cancelled: CancellationCheck | None = None,
    ) -> tuple[SourceFolderItem, ...]:
        normalized = self._normalized_source_path(source_text)
        if not self._filesystem.exists(normalized) or not self._filesystem.is_dir(normalized):
            raise ValidationError("The source folder is not available.")

        try:
            return self._discovery_service.load_child_folders(normalized, is_cancelled=is_cancelled)
        except OSError as exc:
            raise ValidationError(f"Could not load child folders: {exc}") from exc

    def _normalized_source_path(self, source_text: str) -> Path:
        candidate = os.path.expandvars(os.path.expanduser(source_text.strip().strip('"')))
        if not candidate:
            raise ValidationError("Select a source folder.")
        return self._filesystem.resolve(Path(candidate))
