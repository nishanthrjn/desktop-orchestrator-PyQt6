"""Models for YAML-driven project structure generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ProjectOptions:
    """Creation options supported by project structure templates."""

    overwrite_existing_files: bool = False
    create_git_repo: bool = False
    open_in_vscode: bool = False


@dataclass(frozen=True, slots=True)
class StructureItem:
    """Single file or folder declaration from a template."""

    item_type: str
    path: str
    content: str | None = None


@dataclass(frozen=True, slots=True)
class ProjectTemplate:
    """Parsed project structure template."""

    name: str
    description: str = ""
    version: int | str | None = None
    options: ProjectOptions = field(default_factory=ProjectOptions)
    structure: tuple[StructureItem, ...] = ()
    source_path: Path | None = None


@dataclass(frozen=True, slots=True)
class ProjectStructureValidationResult:
    """Validation outcome for a parsed project structure template."""

    is_valid: bool
    messages: tuple[str, ...] = ()

    @property
    def message_text(self) -> str:
        return "\n".join(self.messages)


@dataclass(frozen=True, slots=True)
class CreationMessage:
    """Detailed creation log message for the UI and tests."""

    level: str
    text: str


@dataclass(frozen=True, slots=True)
class ProjectStructureCreationResult:
    """Summary of a project structure creation attempt."""

    project_root: Path
    created_folders: int = 0
    created_files: int = 0
    skipped_items: int = 0
    failed_items: int = 0
    messages: tuple[CreationMessage, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.failed_items == 0

    def summary_text(self) -> str:
        return (
            f"Created folders: {self.created_folders} | "
            f"Created files: {self.created_files} | "
            f"Skipped: {self.skipped_items} | "
            f"Failed: {self.failed_items}"
        )
