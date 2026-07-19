"""PyMuPDF-based PDF extractor.

PyMuPDF (``fitz``) is an optional dependency; the module imports it lazily so
that the application starts normally even if the package is absent.
"""

from __future__ import annotations

import hashlib
import logging
import statistics
from pathlib import Path

from app.application.services.pdf2md_config import Pdf2MdConfig
from app.domain.pdf2md_models import ExtractionDocument, ImageAsset

_logger = logging.getLogger(__name__)

# Images smaller than this in either dimension are noise (glyphs, 2×2 markers).
_MIN_IMAGE_PX = 80

# Font-size ratios relative to body size → heading level.
_H1_RATIO = 1.6
_H2_RATIO = 1.3
_H3_RATIO = 1.1

# If a page yields fewer than this many non-whitespace characters the text layer
# is considered empty (text stored as raster/vector graphics).  The page is then
# rendered to a PNG as the only reliable way to preserve its content.
_SPARSE_TEXT_THRESHOLD = 200

# DPI used when rendering a full page as a fallback image.
_PAGE_RENDER_DPI = 150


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
        md_parts: list[str] = []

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

        # Shared across all pages: prevent extracting the same embedded image
        # more than once regardless of how many times it appears in the PDF.
        seen_xrefs: set[int] = set()
        seen_hashes: set[bytes] = set()

        for page_num, page in enumerate(doc):
            page_md, page_images, page_warnings = _extract_page(
                page,
                page_num,
                doc=doc,
                pdf_path=pdf_path,
                assets_dir=config.output.assets_dir,
                image_format=config.output.image_format,
                image_offset=len(images),
                seen_xrefs=seen_xrefs,
                seen_hashes=seen_hashes,
            )
            if page_md.strip():
                md_parts.append(page_md)
            images.extend(page_images)
            warnings.extend(page_warnings)

        doc.close()

        return ExtractionDocument(
            markdown_text="\n\n".join(md_parts).strip(),
            images=tuple(images),
            warnings=tuple(warnings),
        )


# ---------------------------------------------------------------------------
# Page extraction
# ---------------------------------------------------------------------------

def _extract_page(
    page: object,
    page_num: int,
    *,
    doc: object,
    pdf_path: Path,
    assets_dir: str,
    image_format: str,
    image_offset: int,
    seen_xrefs: set[int],
    seen_hashes: set[bytes],
) -> tuple[str, list[ImageAsset], list[str]]:
    """Return (markdown, images, warnings) for one page.

    When the text layer is too sparse (body text stored as raster graphics),
    the whole page is rendered to a PNG instead of attempting text extraction.
    Individual embedded images are still extracted alongside the rendered page.
    """
    text_md = page_text_to_markdown(page)
    sparse = _is_text_sparse(text_md)

    images: list[ImageAsset] = []
    img_md: list[str] = []
    warnings: list[str] = []

    if sparse:
        # Render the full page so the user sees the actual content.
        # Embedded images are already visible inside the page render — skip
        # extracting them separately to keep the markdown clean.
        render_asset, render_md, render_warn = _render_full_page(
            page, page_num,
            pdf_path=pdf_path,
            assets_dir=assets_dir,
            image_format=image_format,
            image_offset=image_offset,
            seen_hashes=seen_hashes,
        )
        if render_asset:
            images.append(render_asset)
            img_md.append(render_md)
        warnings.extend(render_warn)
        # Mark all xrefs on this page as seen so cross-page dedup still works.
        try:
            for img_tuple in page.get_images(full=True):  # type: ignore[union-attr]
                seen_xrefs.add(img_tuple[0])
        except Exception:
            pass
    else:
        # Normal path: extract text headings + individual embedded images.
        embedded_images, embedded_md, embedded_warn = _extract_embedded_images(
            page, page_num,
            doc=doc,
            pdf_path=pdf_path,
            assets_dir=assets_dir,
            image_format=image_format,
            image_offset=image_offset + len(images),
            seen_xrefs=seen_xrefs,
            seen_hashes=seen_hashes,
        )
        images.extend(embedded_images)
        img_md.extend(embedded_md)
        warnings.extend(embedded_warn)

    parts: list[str] = []
    if not sparse and text_md.strip():
        parts.append(text_md)
    parts.extend(img_md)

    return "\n\n".join(parts), images, warnings


def _is_text_sparse(text_md: str) -> bool:
    """Return True when the text layer contains too few characters to be useful."""
    non_ws = sum(1 for c in text_md if not c.isspace())
    return non_ws < _SPARSE_TEXT_THRESHOLD


def _render_full_page(
    page: object,
    page_num: int,
    *,
    pdf_path: Path,
    assets_dir: str,
    image_format: str,
    image_offset: int,
    seen_hashes: set[bytes],
) -> tuple[ImageAsset | None, str, list[str]]:
    """Render the entire page to a raster image as a text-extraction fallback."""
    import fitz

    try:
        scale = _PAGE_RENDER_DPI / 72.0
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)  # type: ignore[union-attr]
        if pix.n > 4:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        img_bytes: bytes = pix.tobytes(image_format)
        pix = None
    except Exception as exc:
        msg = f"Page {page_num + 1}: could not render ({exc})"
        return None, "", [msg]

    content_hash = hashlib.md5(img_bytes).digest()
    if content_hash in seen_hashes:
        return None, "", []
    seen_hashes.add(content_hash)

    img_name = f"page{page_num + 1}_full.{image_format}"
    rel_path = f"{assets_dir}/{img_name}"
    alt = f"Page {page_num + 1}"

    asset = ImageAsset(
        source_path=pdf_path,
        relative_output_path=rel_path,
        alt_text=alt,
        image_bytes=img_bytes,
    )
    return asset, f"\n![{alt}]({rel_path})\n", []


def _extract_embedded_images(
    page: object,
    page_num: int,
    *,
    doc: object,
    pdf_path: Path,
    assets_dir: str,
    image_format: str,
    image_offset: int,
    seen_xrefs: set[int],
    seen_hashes: set[bytes],
) -> tuple[list[ImageAsset], list[str], list[str]]:
    """Extract non-duplicate embedded images above the minimum size threshold."""
    import fitz

    images: list[ImageAsset] = []
    img_md: list[str] = []
    warnings: list[str] = []

    # get_images(full=True): (xref, smask, width, height, bpc, cs, acs, name, filter, ref)
    try:
        raw_images = page.get_images(full=True)  # type: ignore[union-attr]
    except Exception:
        return [], [], []

    for img_tuple in raw_images:
        xref: int = img_tuple[0]
        w: int = img_tuple[2]
        h: int = img_tuple[3]

        if not xref or xref in seen_xrefs:
            continue
        if w < _MIN_IMAGE_PX or h < _MIN_IMAGE_PX:
            continue  # 2×2 glyph markers, tiny icons, etc.

        try:
            pix = fitz.Pixmap(doc, xref)  # type: ignore[union-attr]
            if pix.n > 4:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            img_bytes: bytes = pix.tobytes(image_format)
            pix = None
        except Exception as exc:
            seen_xrefs.add(xref)
            warnings.append(f"Page {page_num + 1}: image xref {xref} failed ({exc})")
            continue

        seen_xrefs.add(xref)

        # Hash-based dedup: catches same pixel data with different xrefs (Form
        # XObjects, repeated header/footer logos embedded multiple times).
        content_hash = hashlib.md5(img_bytes).digest()
        if content_hash in seen_hashes:
            continue
        seen_hashes.add(content_hash)

        img_idx = image_offset + len(images) + 1
        img_name = f"page{page_num + 1}_img{img_idx}.{image_format}"
        rel_path = f"{assets_dir}/{img_name}"
        alt = f"Figure {img_idx} from page {page_num + 1}"

        images.append(
            ImageAsset(
                source_path=pdf_path,
                relative_output_path=rel_path,
                alt_text=alt,
                image_bytes=img_bytes,
            )
        )
        img_md.append(f"\n![{alt}]({rel_path})\n")

    return images, img_md, warnings


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

def page_text_to_markdown(page: object) -> str:
    """Build Markdown from page text using font-size-based heading detection."""
    import fitz

    try:
        flags = (
            fitz.TEXT_PRESERVE_LIGATURES
            | fitz.TEXT_PRESERVE_WHITESPACE
            | fitz.TEXT_DEHYPHENATE
        )
        page_dict = page.get_text("dict", flags=flags)  # type: ignore[union-attr]
    except Exception:
        try:
            return page.get_text("text") or ""  # type: ignore[union-attr]
        except Exception:
            return ""

    blocks = page_dict.get("blocks", [])

    # Median font size across all visible spans → body size reference.
    sizes: list[float] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "").strip()
                if text:
                    sizes.append(float(span.get("size", 12)))

    body_size: float = statistics.median(sizes) if sizes else 12.0

    md_lines: list[str] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        block_parts: list[str] = []
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            line_text = "".join(s.get("text", "") for s in spans).strip()
            if not line_text:
                continue
            max_size = max(float(s.get("size", 0)) for s in spans)
            ratio = max_size / body_size if body_size > 0 else 1.0
            if ratio >= _H1_RATIO:
                block_parts.append(f"# {line_text}")
            elif ratio >= _H2_RATIO:
                block_parts.append(f"## {line_text}")
            elif ratio >= _H3_RATIO:
                block_parts.append(f"### {line_text}")
            else:
                block_parts.append(line_text)
        if block_parts:
            md_lines.append("\n".join(block_parts))

    return "\n\n".join(md_lines)


# Backwards-compatible private alias for callers/tests written before the
# formatter became a shared PDF utility.
_page_text_to_markdown = page_text_to_markdown
