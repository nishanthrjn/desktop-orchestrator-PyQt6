"""Marker-based PDF extractor.

Marker (``marker``) is a heavy optional dependency; it is imported lazily so
the application starts normally if the package is absent.
"""

from __future__ import annotations

from pathlib import Path

from app.application.services.pdf2md_config import Pdf2MdConfig
from app.domain.pdf2md_models import ExtractionDocument


def _marker_available() -> bool:
    try:
        import marker  # noqa: F401
        return True
    except ImportError:
        return False


class MarkerExtractor:
    """Extract Markdown from a PDF using the Marker library."""

    @property
    def name(self) -> str:
        return "marker"

    def is_available(self) -> bool:
        return _marker_available()

    def extract(self, pdf_path: Path, config: Pdf2MdConfig) -> ExtractionDocument:
        try:
            from marker.convert import convert_single_pdf
            from marker.models import load_all_models
        except ImportError as exc:
            raise RuntimeError(
                "Marker is not installed. Install it with: pip install marker-pdf"
            ) from exc

        warnings: list[str] = []

        try:
            model_lst = load_all_models()
            full_text, images, metadata = convert_single_pdf(
                str(pdf_path),
                model_lst,
                langs=config.ocr.lang.split("+") if config.ocr.lang else None,
                batch_multiplier=1,
            )
        except Exception as exc:
            raise RuntimeError(f"Marker extraction failed for {pdf_path.name}: {exc}") from exc

        from app.domain.pdf2md_models import ImageAsset

        image_assets: list[ImageAsset] = []
        assets_dir = config.output.assets_dir
        for img_name in images:
            rel_path = f"{assets_dir}/{img_name}"
            image_assets.append(
                ImageAsset(
                    source_path=pdf_path,
                    relative_output_path=rel_path,
                    alt_text=img_name,
                )
            )

        if metadata.get("warnings"):
            warnings.extend(str(w) for w in metadata["warnings"])

        return ExtractionDocument(
            markdown_text=full_text or "",
            images=tuple(image_assets),
            warnings=tuple(warnings),
        )
