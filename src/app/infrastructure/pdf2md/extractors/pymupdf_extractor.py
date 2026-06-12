"""PyMuPDF-based PDF extractor.

PyMuPDF (``fitz``) is an optional dependency; the module imports it lazily so
that the application starts normally even if the package is absent.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from app.application.services.pdf2md_config import Pdf2MdConfig
from app.domain.pdf2md_models import ExtractionDocument, ImageAsset

_logger = logging.getLogger(__name__)


def _fitz_available() -> bool:
    try:
        import fitz  # noqa: F401
        return True
    except ImportError:
        return False


class PyMuPDFExtractor:
    """Extract Markdown content from a PDF using PyMuPDF (fitz)."""

    @property
    def name(self) -> str:
        return "pymupdf"

    def is_available(self) -> bool:
        return _fitz_available()

    def extract(self, pdf_path: Path, config: Pdf2MdConfig) -> ExtractionDocument:
        try:
            import fitz
        except ImportError as exc:
            raise RuntimeError(
                "PyMuPDF is not installed. Install it with: pip install pymupdf"
            ) from exc

        warnings: list[str] = []
        images: list[ImageAsset] = []

        try:
            doc = fitz.open(str(pdf_path))
        except Exception as exc:
            raise RuntimeError(f"Cannot open PDF {pdf_path.name}: {exc}") from exc

        if doc.is_encrypted:
            password = config.preprocessing.decrypt_password
            if password and not doc.authenticate(password):
                doc.close()
                raise RuntimeError(
                    f"PDF {pdf_path.name} is password-protected and the provided password is wrong."
                )
            elif not password:
                doc.close()
                raise RuntimeError(
                    f"PDF {pdf_path.name} is password-protected. Provide decrypt_password in config."
                )

        md_parts: list[str] = []
        assets_dir = config.output.assets_dir

        for page_num, page in enumerate(doc):
            page_md = _extract_page_markdown(page)
            if page_md.strip():
                md_parts.append(page_md)

            for img_index, img in enumerate(page.get_images(full=True)):
                xref = img[0]
                try:
                    pix = fitz.Pixmap(doc, xref)
                    if pix.n > 4:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    img_name = f"page{page_num + 1}_img{img_index + 1}.{config.output.image_format}"
                    rel_path = f"{assets_dir}/{img_name}"
                    images.append(
                        ImageAsset(
                            source_path=pdf_path,
                            relative_output_path=rel_path,
                            alt_text=f"Image {img_index + 1} from page {page_num + 1}",
                        )
                    )
                    md_parts.append(f"\n![Image {img_index + 1} from page {page_num + 1}]({rel_path})\n")
                    pix = None
                except Exception as exc:
                    warnings.append(
                        f"Page {page_num + 1} image {img_index + 1}: could not extract ({exc})"
                    )

        doc.close()

        markdown_text = "\n\n".join(md_parts).strip()
        return ExtractionDocument(
            markdown_text=markdown_text,
            images=tuple(images),
            warnings=tuple(warnings),
        )


def _extract_page_markdown(page: object) -> str:
    """Extract text from a page as best-effort Markdown."""
    try:
        text = page.get_text("markdown")  # type: ignore[union-attr]
        if text and text.strip():
            return text
    except (AttributeError, Exception):
        pass

    try:
        blocks = page.get_text("dict")["blocks"]  # type: ignore[union-attr]
    except Exception:
        return page.get_text("text") or ""  # type: ignore[union-attr]

    lines: list[str] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line_block in block.get("lines", []):
            spans = line_block.get("spans", [])
            if not spans:
                continue
            text_parts: list[str] = []
            max_size = max((s.get("size", 0) for s in spans), default=0)
            for span in spans:
                text_parts.append(span.get("text", ""))
            text = "".join(text_parts).strip()
            if not text:
                continue
            if max_size > 18:
                lines.append(f"# {text}")
            elif max_size > 14:
                lines.append(f"## {text}")
            else:
                lines.append(text)
    return "\n\n".join(lines)
