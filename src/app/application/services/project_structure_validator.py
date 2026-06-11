"""Validation for YAML-driven project structure templates."""

from __future__ import annotations

from pathlib import PureWindowsPath

from app.domain.project_structure_models import ProjectStructureValidationResult, ProjectTemplate, StructureItem


class ProjectStructureValidator:
    """Validate templates before preview or disk creation."""

    _VALID_ITEM_TYPES = {"file", "folder"}
    _WINDOWS_INVALID_CHARACTERS = set('<>:"|?*')

    def validate(self, template: ProjectTemplate) -> ProjectStructureValidationResult:
        messages: list[str] = []

        if not template.name.strip():
            messages.append("project.name is required.")
        else:
            messages.extend(self._validate_relative_path(template.name, field_name="project.name", allow_separator=False))

        if not template.structure:
            messages.append("structure is required and must contain at least one item.")

        seen: dict[str, StructureItem] = {}
        normalized_items: list[tuple[str, StructureItem]] = []
        for index, item in enumerate(template.structure, start=1):
            label = f"structure item {index}"
            if not item.item_type:
                messages.append(f"{label} must have type.")
            elif item.item_type not in self._VALID_ITEM_TYPES:
                messages.append(f"{label} type must be either folder or file.")

            if not item.path:
                messages.append(f"{label} must have path.")
                continue

            path_errors = self._validate_relative_path(item.path, field_name=f"{label} path", allow_separator=True)
            messages.extend(path_errors)
            if path_errors:
                continue

            normalized = self._normalize_key(item.path)
            existing = seen.get(normalized)
            if existing is not None:
                messages.append(f"Duplicate path detected: {item.path}")
                continue
            seen[normalized] = item
            normalized_items.append((normalized, item))

        file_paths = {path for path, item in normalized_items if item.item_type == "file"}
        for path, item in normalized_items:
            parts = path.split("/")
            for depth in range(1, len(parts)):
                prefix = "/".join(parts[:depth])
                if prefix in file_paths:
                    messages.append(
                        f"{item.path} conflicts with file path {prefix}; a file cannot contain child items."
                    )
                    break

        return ProjectStructureValidationResult(is_valid=not messages, messages=tuple(messages))

    def _validate_relative_path(self, value: str, *, field_name: str, allow_separator: bool) -> list[str]:
        messages: list[str] = []
        stripped = value.strip()
        if not stripped:
            return [f"{field_name} must not be empty."]

        if stripped.startswith(("/", "\\")):
            messages.append(f"{field_name} must not start with / or \\.")

        windows_path = PureWindowsPath(stripped)
        if windows_path.is_absolute():
            messages.append(f"{field_name} must be relative and must not be absolute.")

        raw_parts = [part for segment in stripped.split("/") for part in segment.split("\\")]
        if ".." in raw_parts:
            messages.append(f"{field_name} must not contain ..")
        if "." in raw_parts:
            messages.append(f"{field_name} must not contain standalone . path segments.")
        if not allow_separator and len([part for part in raw_parts if part]) > 1:
            messages.append(f"{field_name} must be a single folder name.")

        for part in raw_parts:
            if not part:
                continue
            if any(character in self._WINDOWS_INVALID_CHARACTERS for character in part):
                messages.append(f"{field_name} contains Windows-invalid characters: < > : \" | ? *.")
                break
        return messages

    @staticmethod
    def _normalize_key(path: str) -> str:
        parts = [part for segment in path.strip().split("/") for part in segment.split("\\") if part]
        return "/".join(parts).lower()
