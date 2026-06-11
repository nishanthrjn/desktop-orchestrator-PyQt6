"""Safe filesystem creation for project structure templates."""

from __future__ import annotations

import logging
from pathlib import Path

from app.domain.project_structure_models import (
    CreationMessage,
    ProjectStructureCreationResult,
    ProjectTemplate,
    StructureItem,
)


class ProjectStructureService:
    """Create folders and files from a validated project template."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self._logger = logger or logging.getLogger(__name__)

    def create(self, target_directory: Path, template: ProjectTemplate) -> ProjectStructureCreationResult:
        messages: list[CreationMessage] = []
        created_folders = 0
        created_files = 0
        skipped_items = 0
        failed_items = 0

        target_root = Path(target_directory).expanduser()
        project_root = target_root / template.name
        try:
            resolved_target_root = target_root.resolve(strict=False)
            resolved_project_root = project_root.resolve(strict=False)
            resolved_project_root.relative_to(resolved_target_root)
        except OSError as exc:
            return ProjectStructureCreationResult(
                project_root=project_root,
                failed_items=1,
                messages=(CreationMessage("error", f"Could not resolve project root: {exc}"),),
            )
        except ValueError:
            return ProjectStructureCreationResult(
                project_root=project_root,
                failed_items=1,
                messages=(CreationMessage("error", "Project root must stay inside the selected target directory."),),
            )

        self._logger.info("Creating project structure at %s", resolved_project_root)

        try:
            if project_root.exists() and not project_root.is_dir():
                raise OSError("Project root exists and is not a folder.")
            if not project_root.exists():
                project_root.mkdir(parents=True, exist_ok=True)
                created_folders += 1
                messages.append(CreationMessage("success", f"Created folder: {project_root}"))
        except OSError as exc:
            self._logger.exception("Failed to create project root %s", project_root)
            return ProjectStructureCreationResult(
                project_root=project_root,
                failed_items=1,
                messages=(CreationMessage("error", f"Failed to create project root: {exc}"),),
            )

        folder_items = tuple(item for item in template.structure if item.item_type == "folder")
        file_items = tuple(item for item in template.structure if item.item_type == "file")

        for item in folder_items:
            path, error = self._safe_output_path(resolved_project_root, item)
            if error is not None:
                failed_items += 1
                messages.append(CreationMessage("error", error))
                continue
            try:
                if path.exists() and not path.is_dir():
                    raise OSError("A file already exists at this folder path.")
                if not path.exists():
                    path.mkdir(parents=True, exist_ok=True)
                    created_folders += 1
                    messages.append(CreationMessage("success", f"Created folder: {path}"))
                else:
                    skipped_items += 1
                    messages.append(CreationMessage("info", f"Folder already exists: {path}"))
            except OSError as exc:
                failed_items += 1
                self._logger.exception("Failed to create folder %s", path)
                messages.append(CreationMessage("error", f"Failed to create folder {path}: {exc}"))

        for item in file_items:
            path, error = self._safe_output_path(resolved_project_root, item)
            if error is not None:
                failed_items += 1
                messages.append(CreationMessage("error", error))
                continue
            try:
                parent = path.parent
                if not parent.exists():
                    parent.mkdir(parents=True, exist_ok=True)
                    created_folders += 1
                    messages.append(CreationMessage("success", f"Created folder: {parent}"))
                if path.exists() and path.is_dir():
                    raise OSError("A folder already exists at this file path.")
                if path.exists() and not template.options.overwrite_existing_files:
                    skipped_items += 1
                    messages.append(CreationMessage("warning", f"Skipped existing file: {path}"))
                    continue
                if path.exists() and template.options.overwrite_existing_files:
                    path.write_text(item.content or "", encoding="utf-8")
                    created_files += 1
                    messages.append(CreationMessage("success", f"Overwrote file: {path}"))
                    continue
                path.write_text(item.content or "", encoding="utf-8")
                created_files += 1
                messages.append(CreationMessage("success", f"Created file: {path}"))
            except OSError as exc:
                failed_items += 1
                self._logger.exception("Failed to create file %s", path)
                messages.append(CreationMessage("error", f"Failed to create file {path}: {exc}"))

        return ProjectStructureCreationResult(
            project_root=project_root,
            created_folders=created_folders,
            created_files=created_files,
            skipped_items=skipped_items,
            failed_items=failed_items,
            messages=tuple(messages),
        )

    @staticmethod
    def _safe_output_path(project_root: Path, item: StructureItem) -> tuple[Path, str | None]:
        candidate = project_root / item.path
        try:
            resolved = candidate.resolve(strict=False)
            resolved.relative_to(project_root)
        except (OSError, ValueError):
            return candidate, f"Rejected unsafe output path: {item.path}"
        return resolved, None
