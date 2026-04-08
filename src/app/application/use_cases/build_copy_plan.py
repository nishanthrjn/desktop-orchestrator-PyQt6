"""Use case for converting reviewed scan selections into an executable copy plan."""

from __future__ import annotations

from pathlib import Path

from app.domain.enums import CopyPlanAction, FileClassification, OverwritePolicy
from app.domain.errors import ValidationError
from app.domain.models import CopyPlan, CopySelection, PlannedCopyItem
from app.domain.ports import FileSystemGateway


class BuildCopyPlanUseCase:
    """Create a deterministic selective-copy plan from reviewed non-duplicate items."""

    def __init__(self, filesystem: FileSystemGateway) -> None:
        self._filesystem = filesystem

    def execute(self, selection: CopySelection) -> CopyPlan:
        if not selection.selected_items:
            raise ValidationError("Select at least one non-duplicate file before copying.")

        planned_items: list[PlannedCopyItem] = []
        folder_creations: set[Path] = set()
        bytes_to_copy = 0

        for match in selection.selected_items:
            if match.classification != FileClassification.NON_DUPLICATE:
                raise ValidationError("Only non-duplicate files can be copied in duplicate-aware mode.")

            source_file = match.source_file
            destination_path = selection.destination_root / source_file.relative_path
            action = CopyPlanAction.COPY
            reason: str | None = None

            if self._filesystem.exists(destination_path):
                if self._filesystem.is_dir(destination_path):
                    action = CopyPlanAction.SKIP
                    reason = "Destination path already exists as a folder."
                elif selection.overwrite_policy == OverwritePolicy.SKIP:
                    action = CopyPlanAction.SKIP
                    reason = "Destination file already exists and overwrite policy is Skip Existing."
                elif selection.overwrite_policy == OverwritePolicy.RENAME:
                    destination_path = self._next_available_path(destination_path)
                    reason = "Renamed to avoid overwriting an existing destination file."
                else:
                    reason = "Existing destination file will be overwritten."

            planned_items.append(
                PlannedCopyItem(
                    source_file=source_file,
                    destination_path=destination_path,
                    action=action,
                    reason=reason,
                )
            )
            if action == CopyPlanAction.COPY:
                bytes_to_copy += source_file.size
                folder_creations.add(destination_path.parent)

        sorted_folders = tuple(sorted(folder_creations, key=lambda value: str(value).lower()))
        return CopyPlan(
            planned_items=tuple(planned_items),
            bytes_to_copy=bytes_to_copy,
            folder_creations=sorted_folders,
            overwrite_policy=selection.overwrite_policy,
        )

    def _next_available_path(self, path: Path) -> Path:
        suffix = "".join(path.suffixes)
        stem = path.name[: -len(suffix)] if suffix else path.name
        counter = 1
        candidate = path
        while self._filesystem.exists(candidate):
            candidate = path.with_name(f"{stem} ({counter}){suffix}")
            counter += 1
        return candidate
