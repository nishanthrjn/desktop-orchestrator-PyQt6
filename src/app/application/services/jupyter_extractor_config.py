"""Strict, command-free YAML configuration for notebook extraction."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

from app.domain.enums import PdfExportOverwritePolicy


class JupyterExtractorConfigError(ValueError):
    pass


def _strict_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise JupyterExtractorConfigError(f"{name} must be a boolean.")
    return value


def _strict_dataclass(cls: type, payload: dict[str, Any], section: str) -> object:
    allowed = {item.name for item in fields(cls)}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise JupyterExtractorConfigError(
            f"Unknown {section} fields: {', '.join(unknown)}."
        )
    return cls(**payload)


@dataclass(frozen=True, slots=True)
class NotebookOutputSettings:
    separate_markdown: bool = True
    combined_markdown: bool = True
    metadata_json: bool = True
    jsonl_chunks: bool = False
    extract_images: bool = True
    output_folder_name: str = "notebook_extraction_output"

    def __post_init__(self) -> None:
        for name in ("separate_markdown", "combined_markdown", "metadata_json",
                     "jsonl_chunks", "extract_images"):
            _strict_bool(getattr(self, name), f"output.{name}")
        from app.application.services.pdf_export_file_naming import sanitize_pdf_stem
        if not self.output_folder_name or Path(self.output_folder_name).name != self.output_folder_name:
            raise JupyterExtractorConfigError("output_folder_name must be one safe folder component.")
        if sanitize_pdf_stem(self.output_folder_name + ".pdf") != self.output_folder_name:
            raise JupyterExtractorConfigError("output_folder_name contains unsafe characters.")
        if not (self.separate_markdown or self.combined_markdown or self.metadata_json):
            raise JupyterExtractorConfigError("At least one primary output must be enabled.")


@dataclass(frozen=True, slots=True)
class NotebookContentSettings:
    include_markdown_cells: bool = True
    include_code_cells: bool = True
    include_outputs: bool = True
    include_text_outputs: bool = True
    include_image_outputs: bool = True
    include_error_outputs: bool = True
    include_execution_counts: bool = False
    include_raw_metadata: bool = False
    skip_empty_cells: bool = True
    skip_hidden_cells: bool = True

    def __post_init__(self) -> None:
        for item in fields(self):
            _strict_bool(getattr(self, item.name), f"content.{item.name}")


@dataclass(frozen=True, slots=True)
class NotebookMarkdownSettings:
    add_cell_headers: bool = True
    add_separators: bool = True
    normalize_headings_for_combined: bool = True
    toc: bool = True
    toc_depth: int = 3

    def __post_init__(self) -> None:
        for name in ("add_cell_headers", "add_separators",
                     "normalize_headings_for_combined", "toc"):
            _strict_bool(getattr(self, name), f"markdown.{name}")
        if type(self.toc_depth) is not int or not 1 <= self.toc_depth <= 6:
            raise JupyterExtractorConfigError("markdown.toc_depth must be between 1 and 6.")


@dataclass(frozen=True, slots=True)
class NotebookChunkingSettings:
    enabled: bool = False
    chunk_size_chars: int = 1800
    chunk_overlap_chars: int = 200
    split_by_headings: bool = True
    split_by_cells: bool = True

    def __post_init__(self) -> None:
        _strict_bool(self.enabled, "chunking.enabled")
        _strict_bool(self.split_by_headings, "chunking.split_by_headings")
        _strict_bool(self.split_by_cells, "chunking.split_by_cells")
        if type(self.chunk_size_chars) is not int or self.chunk_size_chars <= 0:
            raise JupyterExtractorConfigError("chunk_size_chars must be a positive integer.")
        if type(self.chunk_overlap_chars) is not int or self.chunk_overlap_chars < 0:
            raise JupyterExtractorConfigError("chunk_overlap_chars cannot be negative.")
        if self.chunk_overlap_chars >= self.chunk_size_chars:
            raise JupyterExtractorConfigError(
                "chunk_overlap_chars must be smaller than chunk_size_chars."
            )


@dataclass(frozen=True, slots=True)
class NotebookSafetySettings:
    overwrite_policy: PdfExportOverwritePolicy = PdfExportOverwritePolicy.UNIQUE_FOLDER
    max_embedded_image_mb: int = 50
    local_processing_only: bool = True
    large_notebook_mb: int = 25
    max_output_text_chars: int = 1_000_000

    def __post_init__(self) -> None:
        if not isinstance(self.overwrite_policy, PdfExportOverwritePolicy):
            raise JupyterExtractorConfigError("safety.overwrite_policy is invalid.")
        _strict_bool(self.local_processing_only, "safety.local_processing_only")
        if not self.local_processing_only:
            raise JupyterExtractorConfigError("Notebook extraction is local-only.")
        for name in ("max_embedded_image_mb", "large_notebook_mb", "max_output_text_chars"):
            if type(getattr(self, name)) is not int or getattr(self, name) <= 0:
                raise JupyterExtractorConfigError(f"safety.{name} must be a positive integer.")


@dataclass(frozen=True, slots=True)
class JupyterExtractorConfig:
    enable: bool = True
    output: NotebookOutputSettings = field(default_factory=NotebookOutputSettings)
    content: NotebookContentSettings = field(default_factory=NotebookContentSettings)
    markdown: NotebookMarkdownSettings = field(default_factory=NotebookMarkdownSettings)
    chunking: NotebookChunkingSettings = field(default_factory=NotebookChunkingSettings)
    safety: NotebookSafetySettings = field(default_factory=NotebookSafetySettings)

    def __post_init__(self) -> None:
        _strict_bool(self.enable, "jupyter_extractor.enable")


def default_config() -> JupyterExtractorConfig:
    return JupyterExtractorConfig()


def load_config(path: Path) -> JupyterExtractorConfig:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise JupyterExtractorConfigError(f"Cannot read config file {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise JupyterExtractorConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if payload is None:
        return default_config()
    if not isinstance(payload, dict):
        raise JupyterExtractorConfigError("Configuration must be a YAML mapping.")
    root = payload.get("jupyter_extractor", payload)
    if not isinstance(root, dict):
        raise JupyterExtractorConfigError("jupyter_extractor must be a mapping.")
    unknown = sorted(set(root) - {"enable", "output", "content", "markdown", "chunking", "safety"})
    if unknown:
        raise JupyterExtractorConfigError(f"Unknown configuration fields: {', '.join(unknown)}.")
    policy_values = {
        "ask": PdfExportOverwritePolicy.ASK,
        "overwrite": PdfExportOverwritePolicy.OVERWRITE,
        "skip": PdfExportOverwritePolicy.SKIP,
        "create_unique_folder": PdfExportOverwritePolicy.UNIQUE_FOLDER,
    }
    safety = dict(_mapping(root, "safety"))
    policy = safety.get("overwrite_policy", "create_unique_folder")
    if policy not in policy_values:
        raise JupyterExtractorConfigError(
            "overwrite_policy must be ask, overwrite, skip, or create_unique_folder."
        )
    safety["overwrite_policy"] = policy_values[policy]
    return JupyterExtractorConfig(
        enable=root.get("enable", True),
        output=_strict_dataclass(NotebookOutputSettings, _mapping(root, "output"), "output"),
        content=_strict_dataclass(NotebookContentSettings, _mapping(root, "content"), "content"),
        markdown=_strict_dataclass(NotebookMarkdownSettings, _mapping(root, "markdown"), "markdown"),
        chunking=_strict_dataclass(NotebookChunkingSettings, _mapping(root, "chunking"), "chunking"),
        safety=_strict_dataclass(NotebookSafetySettings, safety, "safety"),
    )


def _mapping(root: dict[str, Any], name: str) -> dict[str, Any]:
    value = root.get(name, {})
    if not isinstance(value, dict):
        raise JupyterExtractorConfigError(f"{name} must be a mapping.")
    return value

