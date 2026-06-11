"""YAML parser for project structure templates."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.domain.project_structure_models import ProjectOptions, ProjectTemplate, StructureItem


class ProjectStructureParseError(ValueError):
    """Raised when a YAML template cannot be parsed into the supported schema."""


class ProjectStructureParser:
    """Parse YAML project structure templates without evaluating arbitrary code."""

    _SUPPORTED_EXTENSIONS = {".yaml", ".yml"}

    def parse_file(self, template_path: Path) -> ProjectTemplate:
        path = Path(template_path)
        if path.suffix.lower() not in self._SUPPORTED_EXTENSIONS:
            raise ProjectStructureParseError("Template file must use .yaml or .yml.")
        if not path.exists():
            raise ProjectStructureParseError(f"Template file does not exist: {path}")
        if not path.is_file():
            raise ProjectStructureParseError(f"Template path is not a file: {path}")
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ProjectStructureParseError(f"Could not read template file: {exc}") from exc
        template = self.parse_text(text, source_path=path)
        return template

    def parse_text(self, text: str, *, source_path: Path | None = None) -> ProjectTemplate:
        try:
            import yaml
        except ModuleNotFoundError as exc:
            raise ProjectStructureParseError("PyYAML is required to read project templates.") from exc

        try:
            raw = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ProjectStructureParseError(f"YAML syntax error: {exc}") from exc

        if raw is None:
            raise ProjectStructureParseError("Template is empty.")
        if not isinstance(raw, dict):
            raise ProjectStructureParseError("Template root must be a mapping.")

        project_raw = raw.get("project") or {}
        if project_raw is not None and not isinstance(project_raw, dict):
            raise ProjectStructureParseError("project must be a mapping.")

        options_raw = raw.get("options") or {}
        if options_raw is not None and not isinstance(options_raw, dict):
            raise ProjectStructureParseError("options must be a mapping.")

        structure_raw = raw.get("structure", [])
        if structure_raw is not None and not isinstance(structure_raw, list):
            raise ProjectStructureParseError("structure must be a list.")

        structure: list[StructureItem] = []
        for index, item_raw in enumerate(structure_raw or [], start=1):
            if not isinstance(item_raw, dict):
                raise ProjectStructureParseError(f"structure item {index} must be a mapping.")
            content = item_raw.get("content")
            structure.append(
                StructureItem(
                    item_type=self._string_or_empty(item_raw.get("type")),
                    path=self._string_or_empty(item_raw.get("path")),
                    content=content if content is None or isinstance(content, str) else str(content),
                )
            )

        return ProjectTemplate(
            name=self._string_or_empty(project_raw.get("name")),
            description=self._string_or_empty(project_raw.get("description")),
            version=project_raw.get("version"),
            options=ProjectOptions(
                overwrite_existing_files=bool(options_raw.get("overwrite_existing_files", False)),
                create_git_repo=bool(options_raw.get("create_git_repo", False)),
                open_in_vscode=bool(options_raw.get("open_in_vscode", False)),
            ),
            structure=tuple(structure),
            source_path=source_path,
        )

    @staticmethod
    def _string_or_empty(value: Any) -> str:
        return value if isinstance(value, str) else ""
