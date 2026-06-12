"""YAML-based configuration for the PDF-to-Markdown conversion and merge feature."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


_SUPPORTED_ENGINES = ("pymupdf", "marker")
_SUPPORTED_ASSET_HANDLINGS = ("copy", "move", "symlink")
_SUPPORTED_SORT_BY = ("filename", "metadata", "custom")


def _assert_safe_relative_dir(name: str, field_name: str) -> None:
    """Raise ValueError if `name` is absolute or contains path traversal.

    On Windows, paths like ``/tmp/assets`` are drive-relative (not caught by
    ``Path.is_absolute()``) so we also reject names that start with ``/`` or
    ``\\`` to be consistent across platforms.
    """
    p = Path(name)
    if p.is_absolute():
        raise ValueError(f"{field_name} must be a relative path; got {name!r}")
    if name.startswith("/") or name.startswith("\\"):
        raise ValueError(f"{field_name} must be a relative path; got {name!r}")
    for part in p.parts:
        if part == "..":
            raise ValueError(f"{field_name} must not contain '..'; got {name!r}")


@dataclass(frozen=True, slots=True)
class MarkerConfig:
    use_gpu: bool = False
    enable_equations: bool = True


@dataclass(frozen=True, slots=True)
class TablesConfig:
    method: str = "basic"


@dataclass(frozen=True, slots=True)
class OcrConfig:
    enabled: bool = False
    lang: str = "eng"
    engine: str = "tesseract"


@dataclass(frozen=True, slots=True)
class OutputConfig:
    image_format: str = "png"
    assets_dir: str = "assets"
    keep_line_breaks: bool = False

    def __post_init__(self) -> None:
        _assert_safe_relative_dir(self.assets_dir, "output.assets_dir")


@dataclass(frozen=True, slots=True)
class PreprocessingConfig:
    decrypt_password: str | None = None
    force_ocr: bool = False
    skip_scanned_classification: bool = False


@dataclass(frozen=True, slots=True)
class SortConfig:
    by: str = "filename"
    custom_order: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.by not in _SUPPORTED_SORT_BY:
            raise ValueError(
                f"merge.sort.by must be one of {_SUPPORTED_SORT_BY}; got {self.by!r}"
            )


@dataclass(frozen=True, slots=True)
class MergeConfig:
    enable: bool = False
    output_filename: str = "combined.md"
    document_title: str | None = None
    toc: bool = True
    toc_depth: int = 3
    insert_separators: bool = True
    asset_handling: str = "copy"
    asset_dir: str = "assets"
    keep_individual: bool = True
    sort: SortConfig = field(default_factory=SortConfig)

    def __post_init__(self) -> None:
        if self.asset_handling not in _SUPPORTED_ASSET_HANDLINGS:
            raise ValueError(
                f"merge.asset_handling must be one of {_SUPPORTED_ASSET_HANDLINGS}; got {self.asset_handling!r}"
            )
        if not 1 <= self.toc_depth <= 6:
            raise ValueError(f"merge.toc_depth must be between 1 and 6; got {self.toc_depth}")
        if not self.output_filename.endswith(".md"):
            raise ValueError(
                f"merge.output_filename must end with .md; got {self.output_filename!r}"
            )
        _assert_safe_relative_dir(self.asset_dir, "merge.asset_dir")


@dataclass(frozen=True, slots=True)
class Pdf2MdConfig:
    engine: str = "pymupdf"
    marker: MarkerConfig = field(default_factory=MarkerConfig)
    tables: TablesConfig = field(default_factory=TablesConfig)
    ocr: OcrConfig = field(default_factory=OcrConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    preprocessing: PreprocessingConfig = field(default_factory=PreprocessingConfig)
    merge: MergeConfig = field(default_factory=MergeConfig)

    def __post_init__(self) -> None:
        if self.engine not in _SUPPORTED_ENGINES:
            raise ValueError(
                f"engine must be one of {_SUPPORTED_ENGINES}; got {self.engine!r}"
            )


class Pdf2MdConfigError(Exception):
    """Raised when the configuration YAML file is missing, unreadable, or invalid."""


def default_config() -> Pdf2MdConfig:
    """Return the default configuration with all fields at their defaults."""
    return Pdf2MdConfig()


def load_config(path: Path) -> Pdf2MdConfig:
    """Load and validate a YAML configuration file, returning a Pdf2MdConfig.

    Raises Pdf2MdConfigError for missing files, invalid YAML, or constraint violations.
    YAML is parsed with safe_load so no Python code execution is possible.
    """
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise Pdf2MdConfigError(f"Cannot read config file {path}: {exc}") from exc

    try:
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise Pdf2MdConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if data is None:
        return default_config()
    if not isinstance(data, dict):
        raise Pdf2MdConfigError(
            f"Config file must be a YAML mapping; got {type(data).__name__}"
        )

    try:
        return _build_config(data)
    except (ValueError, TypeError) as exc:
        raise Pdf2MdConfigError(f"Invalid configuration in {path}: {exc}") from exc


def _build_config(data: dict[str, Any]) -> Pdf2MdConfig:
    marker_raw: dict[str, Any] = data.get("marker") or {}
    tables_raw: dict[str, Any] = data.get("tables") or {}
    ocr_raw: dict[str, Any] = data.get("ocr") or {}
    output_raw: dict[str, Any] = data.get("output") or {}
    preprocessing_raw: dict[str, Any] = data.get("preprocessing") or {}
    merge_raw: dict[str, Any] = dict(data.get("merge") or {})
    sort_raw: dict[str, Any] = merge_raw.pop("sort", None) or {}

    sort_config = SortConfig(
        by=sort_raw.get("by", "filename"),
        custom_order=tuple(sort_raw.get("custom_order") or []),
    )
    merge_config = MergeConfig(
        enable=bool(merge_raw.get("enable", False)),
        output_filename=str(merge_raw.get("output_filename", "combined.md")),
        document_title=merge_raw.get("document_title") or None,
        toc=bool(merge_raw.get("toc", True)),
        toc_depth=int(merge_raw.get("toc_depth", 3)),
        insert_separators=bool(merge_raw.get("insert_separators", True)),
        asset_handling=str(merge_raw.get("asset_handling", "copy")),
        asset_dir=str(merge_raw.get("asset_dir", "assets")),
        keep_individual=bool(merge_raw.get("keep_individual", True)),
        sort=sort_config,
    )

    return Pdf2MdConfig(
        engine=str(data.get("engine", "pymupdf")),
        marker=MarkerConfig(
            use_gpu=bool(marker_raw.get("use_gpu", False)),
            enable_equations=bool(marker_raw.get("enable_equations", True)),
        ),
        tables=TablesConfig(method=str(tables_raw.get("method", "basic"))),
        ocr=OcrConfig(
            enabled=bool(ocr_raw.get("enabled", False)),
            lang=str(ocr_raw.get("lang", "eng")),
            engine=str(ocr_raw.get("engine", "tesseract")),
        ),
        output=OutputConfig(
            image_format=str(output_raw.get("image_format", "png")),
            assets_dir=str(output_raw.get("assets_dir", "assets")),
            keep_line_breaks=bool(output_raw.get("keep_line_breaks", False)),
        ),
        preprocessing=PreprocessingConfig(
            decrypt_password=preprocessing_raw.get("decrypt_password") or None,
            force_ocr=bool(preprocessing_raw.get("force_ocr", False)),
            skip_scanned_classification=bool(
                preprocessing_raw.get("skip_scanned_classification", False)
            ),
        ),
        merge=merge_config,
    )
