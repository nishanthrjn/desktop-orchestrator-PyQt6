"""Strict YAML configuration for PDF Intelligence Extractor."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.domain.enums import PdfExportOverwritePolicy
from app.domain.pdf_intelligence_models import VisualArchiveMode


class PdfIntelligenceConfigError(ValueError):
    """Raised when PDF Intelligence configuration is invalid."""


@dataclass(frozen=True, slots=True)
class ClassificationSettings:
    min_text_chars_for_text_page: int = 80
    min_words_for_text_page: int = 15
    full_page_image_coverage_threshold: float = 0.80
    image_heavy_coverage_threshold: float = 0.40

    def __post_init__(self) -> None:
        if type(self.min_text_chars_for_text_page) is not int or type(
            self.min_words_for_text_page
        ) is not int:
            raise PdfIntelligenceConfigError("Text and word thresholds must be integers.")
        if self.min_text_chars_for_text_page < 0 or self.min_words_for_text_page < 0:
            raise PdfIntelligenceConfigError("Text and word thresholds cannot be negative.")
        for name, value in (
            ("full_page_image_coverage_threshold", self.full_page_image_coverage_threshold),
            ("image_heavy_coverage_threshold", self.image_heavy_coverage_threshold),
        ):
            if type(value) not in {float, int}:
                raise PdfIntelligenceConfigError(f"{name} must be numeric.")
            if not 0.0 <= value <= 1.0:
                raise PdfIntelligenceConfigError(f"{name} must be between 0 and 1.")
        if self.image_heavy_coverage_threshold > self.full_page_image_coverage_threshold:
            raise PdfIntelligenceConfigError(
                "image_heavy_coverage_threshold cannot exceed the full-page threshold."
            )


@dataclass(frozen=True, slots=True)
class OutputSettings:
    markdown: bool = True
    metadata_json: bool = True
    jsonl_chunks: bool = False
    extracted_images: bool = True
    csv_tables: bool = True
    retain_original_pdf: bool = False

    def __post_init__(self) -> None:
        _require_bools(self)


@dataclass(frozen=True, slots=True)
class ExtractionSettings:
    direct_text: bool = True
    extract_images: bool = True
    extract_tables: bool = True
    preserve_page_references: bool = True
    detect_headings: bool = True
    detect_lists: bool = True
    detect_equations: bool = True

    def __post_init__(self) -> None:
        _require_bools(self)


@dataclass(frozen=True, slots=True)
class OcrSettings:
    enabled: bool = False
    engine: str = "tesseract"
    languages: str = "eng+deu"
    use_ocr_for_scanned_pages: bool = True
    use_ocr_for_mixed_pages: bool = False
    force_ocr: bool = False

    def __post_init__(self) -> None:
        _require_bools(
            self,
            exclude={"engine", "languages"},
        )
        if not isinstance(self.languages, str) or not isinstance(self.engine, str):
            raise PdfIntelligenceConfigError("OCR engine and languages must be strings.")
        if self.engine != "tesseract":
            raise PdfIntelligenceConfigError("Only the optional tesseract OCR engine is supported.")
        if not self.languages or any(
            character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_+-"
            for character in self.languages
        ):
            raise PdfIntelligenceConfigError("OCR languages contain unsupported characters.")


@dataclass(frozen=True, slots=True)
class ScreenshotSettings:
    enabled: bool = True
    mode: VisualArchiveMode = VisualArchiveMode.SCANNED_ONLY
    dpi: int = 200
    image_format: str = "png"

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise PdfIntelligenceConfigError("screenshots.enabled must be a boolean.")
        if type(self.dpi) is not int:
            raise PdfIntelligenceConfigError("screenshots.dpi must be an integer.")
        if not isinstance(self.mode, VisualArchiveMode):
            raise PdfIntelligenceConfigError(
                "screenshots.mode must be a VisualArchiveMode value."
            )
        if self.dpi not in {150, 200, 300}:
            raise PdfIntelligenceConfigError("Screenshot DPI must be 150, 200, or 300.")
        if self.image_format.lower() != "png":
            raise PdfIntelligenceConfigError("Only verified PNG screenshots are supported.")


@dataclass(frozen=True, slots=True)
class ChunkingSettings:
    enabled: bool = False
    chunk_size_chars: int = 1800
    chunk_overlap_chars: int = 200
    split_by_page: bool = True
    split_by_headings: bool = True

    def __post_init__(self) -> None:
        _require_bools(
            self,
            exclude={"chunk_size_chars", "chunk_overlap_chars"},
        )
        if type(self.chunk_size_chars) is not int or type(
            self.chunk_overlap_chars
        ) is not int:
            raise PdfIntelligenceConfigError("Chunk sizes must be integers.")
        if self.chunk_size_chars <= 0:
            raise PdfIntelligenceConfigError("chunk_size_chars must be positive.")
        if self.chunk_overlap_chars < 0:
            raise PdfIntelligenceConfigError("chunk_overlap_chars cannot be negative.")
        if self.chunk_overlap_chars >= self.chunk_size_chars:
            raise PdfIntelligenceConfigError(
                "chunk_overlap_chars must be less than chunk_size_chars."
            )


@dataclass(frozen=True, slots=True)
class SafetySettings:
    overwrite_policy: PdfExportOverwritePolicy = PdfExportOverwritePolicy.UNIQUE_FOLDER
    max_page_pixels: int = 100_000_000
    local_processing_only: bool = True

    def __post_init__(self) -> None:
        if type(self.local_processing_only) is not bool:
            raise PdfIntelligenceConfigError(
                "safety.local_processing_only must be a boolean."
            )
        if type(self.max_page_pixels) is not int:
            raise PdfIntelligenceConfigError("safety.max_page_pixels must be an integer.")
        if not isinstance(self.overwrite_policy, PdfExportOverwritePolicy):
            raise PdfIntelligenceConfigError("safety.overwrite_policy is invalid.")
        if self.max_page_pixels <= 0:
            raise PdfIntelligenceConfigError("max_page_pixels must be positive.")
        if not self.local_processing_only:
            raise PdfIntelligenceConfigError("PDF Intelligence supports local processing only.")


@dataclass(frozen=True, slots=True)
class PdfIntelligenceConfig:
    enabled: bool = True
    default_output_mode: str = "rag_package"
    output: OutputSettings = field(default_factory=OutputSettings)
    classification: ClassificationSettings = field(default_factory=ClassificationSettings)
    extraction: ExtractionSettings = field(default_factory=ExtractionSettings)
    ocr: OcrSettings = field(default_factory=OcrSettings)
    screenshots: ScreenshotSettings = field(default_factory=ScreenshotSettings)
    chunking: ChunkingSettings = field(default_factory=ChunkingSettings)
    safety: SafetySettings = field(default_factory=SafetySettings)

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise PdfIntelligenceConfigError("pdf_intelligence.enable must be a boolean.")
        if self.default_output_mode not in {
            "lightweight_markdown",
            "rag_package",
            "visual_archive",
        }:
            raise PdfIntelligenceConfigError(
                "default_output_mode must be lightweight_markdown, rag_package, "
                "or visual_archive."
            )
        if not (
            self.output.markdown
            or self.output.metadata_json
            or self.output.jsonl_chunks
            or self.output.extracted_images
            or self.output.csv_tables
            or self.output.retain_original_pdf
            or self.screenshots.enabled
        ):
            raise PdfIntelligenceConfigError(
                "At least one extraction output must be enabled."
            )


def default_config() -> PdfIntelligenceConfig:
    return PdfIntelligenceConfig()


def load_config(path: Path) -> PdfIntelligenceConfig:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PdfIntelligenceConfigError(f"Cannot read config file {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise PdfIntelligenceConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if payload is None:
        return default_config()
    if not isinstance(payload, dict):
        raise PdfIntelligenceConfigError("Configuration must be a YAML mapping.")
    root = payload.get("pdf_intelligence", payload)
    if not isinstance(root, dict):
        raise PdfIntelligenceConfigError("pdf_intelligence must be a YAML mapping.")
    try:
        return _build_config(root)
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, PdfIntelligenceConfigError):
            raise
        raise PdfIntelligenceConfigError(f"Invalid PDF Intelligence configuration: {exc}") from exc


def _mapping(root: dict[str, Any], name: str) -> dict[str, Any]:
    value = root.get(name, {})
    if not isinstance(value, dict):
        raise PdfIntelligenceConfigError(f"{name} must be a mapping.")
    return value


def _require_bools(value: object, exclude: set[str] | None = None) -> None:
    excluded = exclude or set()
    for field_name in value.__dataclass_fields__:  # type: ignore[attr-defined]
        if field_name in excluded:
            continue
        if type(getattr(value, field_name)) is not bool:
            raise PdfIntelligenceConfigError(f"{field_name} must be a boolean.")


def _enum(enum_type: type, value: object, field_name: str) -> object:
    try:
        return enum_type(value)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in enum_type)
        raise PdfIntelligenceConfigError(f"{field_name} must be one of: {allowed}.") from exc


def _build_config(root: dict[str, Any]) -> PdfIntelligenceConfig:
    allowed_root = {
        "enable",
        "default_output_mode",
        "output",
        "classification",
        "extraction",
        "ocr",
        "screenshots",
        "chunking",
        "safety",
        "visual_archive",
    }
    unknown = sorted(set(root) - allowed_root)
    if unknown:
        raise PdfIntelligenceConfigError(
            f"Unknown PDF Intelligence configuration fields: {', '.join(unknown)}."
        )
    output = _mapping(root, "output")
    classification = _mapping(root, "classification")
    extraction = _mapping(root, "extraction")
    ocr = _mapping(root, "ocr")
    screenshots = _mapping(root, "screenshots")
    chunking = _mapping(root, "chunking")
    safety = _mapping(root, "safety")

    visual_mode = screenshots.get(
        "mode", root.get("visual_archive", VisualArchiveMode.SCANNED_ONLY.value)
    )
    policy_map = {
        "ask": PdfExportOverwritePolicy.ASK,
        "overwrite": PdfExportOverwritePolicy.OVERWRITE,
        "skip": PdfExportOverwritePolicy.SKIP,
        "create_unique_folder": PdfExportOverwritePolicy.UNIQUE_FOLDER,
    }
    policy_value = safety.get("overwrite_policy", "create_unique_folder")
    if policy_value not in policy_map:
        raise PdfIntelligenceConfigError(
            "safety.overwrite_policy must be ask, overwrite, skip, or create_unique_folder."
        )
    return PdfIntelligenceConfig(
        enabled=root.get("enable", True),
        default_output_mode=str(root.get("default_output_mode", "rag_package")),
        output=OutputSettings(**output),
        classification=ClassificationSettings(**classification),
        extraction=ExtractionSettings(**extraction),
        ocr=OcrSettings(**ocr),
        screenshots=ScreenshotSettings(
            enabled=screenshots.get("enabled", True),
            mode=_enum(VisualArchiveMode, visual_mode, "screenshots.mode"),
            dpi=int(screenshots.get("dpi", 200)),
            image_format=str(screenshots.get("image_format", "png")),
        ),
        chunking=ChunkingSettings(**chunking),
        safety=SafetySettings(
            overwrite_policy=policy_map[policy_value],
            max_page_pixels=int(safety.get("max_page_pixels", 100_000_000)),
            local_processing_only=safety.get("local_processing_only", True),
        ),
    )
