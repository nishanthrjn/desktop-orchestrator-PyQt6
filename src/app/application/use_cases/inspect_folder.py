"""Use case for loading folder metadata in the background."""

from __future__ import annotations

import os
from pathlib import Path

from app.domain.errors import ValidationError
from app.domain.models import FolderDetails
from app.domain.ports import CancellationCheck, FileSystemGateway, FolderInspectionService


class InspectFolderUseCase:
    """Validate a folder path and return aggregate metadata for the UI."""

    def __init__(self, filesystem: FileSystemGateway, inspector: FolderInspectionService) -> None:
        self._filesystem = filesystem
        self._inspector = inspector

    def execute(self, path_text: str, *, is_cancelled: CancellationCheck | None = None) -> FolderDetails:
        candidate = os.path.expandvars(os.path.expanduser(path_text.strip().strip('"')))
        if not candidate:
            raise ValidationError("Select a folder to inspect.")

        normalized = self._filesystem.resolve(Path(candidate))
        if not self._filesystem.exists(normalized) or not self._filesystem.is_dir(normalized):
            raise ValidationError("Folder details are only available for an existing folder.")

        return self._inspector.inspect(normalized, is_cancelled=is_cancelled)
