"""Use case for building a deterministic selected-folder robocopy plan."""

from __future__ import annotations

from pathlib import Path

from app.domain.enums import FolderCopyStatus
from app.domain.errors import ValidationError
from app.domain.models import FolderCopyJob, SelectedFolderCopyPlan, SourceFolderItem
from app.domain.ports import FileSystemGateway


class BuildSelectedFolderCopyPlanUseCase:
    """Validate selected folders and map them onto destination robocopy jobs."""

    def __init__(self, filesystem: FileSystemGateway) -> None:
        self._filesystem = filesystem

    def execute(
        self,
        source_root: Path,
        destination_root: Path,
        selected_folders: tuple[SourceFolderItem, ...],
    ) -> SelectedFolderCopyPlan:
        normalized_source = self._filesystem.resolve(source_root)
        normalized_destination = self._filesystem.resolve(destination_root)

        if not self._filesystem.exists(normalized_source) or not self._filesystem.is_dir(normalized_source):
            raise ValidationError("The source folder is not available.")
        if not self._filesystem.exists(normalized_destination) or not self._filesystem.is_dir(normalized_destination):
            raise ValidationError("The destination folder must already exist for selected-folder copy.")
        if not selected_folders:
            raise ValidationError("Select at least one source folder before copying.")

        folder_jobs: list[FolderCopyJob] = []
        normalized_items: list[SourceFolderItem] = []
        seen_destinations: set[str] = set()
        estimated_file_count = 0
        estimated_bytes = 0
        has_complete_file_count = True
        has_complete_size = True

        for item in selected_folders:
            normalized_source_folder = self._filesystem.resolve(item.absolute_path)
            if not self._filesystem.exists(normalized_source_folder) or not self._filesystem.is_dir(normalized_source_folder):
                raise ValidationError(f'Selected folder "{item.name}" is no longer available.')

            relative_path = self._normalized_relative_path(normalized_source, normalized_source_folder, item)
            destination_folder = normalized_destination / relative_path
            destination_key = str(destination_folder).lower()
            if destination_key in seen_destinations:
                raise ValidationError("Selected folders would target the same destination path.")
            seen_destinations.add(destination_key)

            status = FolderCopyStatus.PENDING
            error: str | None = None
            if self._filesystem.exists(destination_folder) and self._filesystem.is_file(destination_folder):
                status = FolderCopyStatus.SKIPPED
                error = "Destination path already exists as a file."

            folder_jobs.append(
                FolderCopyJob(
                    source_folder=normalized_source_folder,
                    destination_folder=destination_folder,
                    status=status,
                    error=error,
                )
            )
            normalized_items.append(
                SourceFolderItem(
                    name=item.name,
                    absolute_path=normalized_source_folder,
                    relative_path=relative_path,
                    selected=True,
                    size=item.size,
                    file_count=item.file_count,
                )
            )

            if item.file_count is None:
                has_complete_file_count = False
            else:
                estimated_file_count += item.file_count

            if item.size is None:
                has_complete_size = False
            else:
                estimated_bytes += item.size

        return SelectedFolderCopyPlan(
            source_root=normalized_source,
            destination_root=normalized_destination,
            selected_folders=tuple(normalized_items),
            total_folder_count=len(normalized_items),
            estimated_file_count=estimated_file_count if has_complete_file_count else None,
            estimated_bytes=estimated_bytes if has_complete_size else None,
            folder_jobs=tuple(folder_jobs),
        )

    @staticmethod
    def _normalized_relative_path(
        source_root: Path,
        source_folder: Path,
        item: SourceFolderItem,
    ) -> Path:
        try:
            relative_path = source_folder.relative_to(source_root)
        except ValueError:
            relative_path = item.relative_path
        if str(relative_path) in {"", "."}:
            return Path(item.name)
        return relative_path
