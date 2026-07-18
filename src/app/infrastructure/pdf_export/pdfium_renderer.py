"""pypdfium2 adapter with deterministic native-resource cleanup."""

from __future__ import annotations

import math
from pathlib import Path

from app.domain.errors import PdfExportError, PdfValidationError
from app.domain.pdf_export_models import PdfDocumentInfo, RenderedPage

_MAX_BITMAP_PIXELS = 64_000_000
_MAX_BITMAP_AXIS = 32_767


def _load_pdfium() -> object:
    try:
        import pypdfium2
    except ImportError as exc:
        raise PdfExportError(
            "pypdfium2 is not installed. Install the project dependencies and try again."
        ) from exc
    return pypdfium2


class PdfiumDocumentSession:
    """One PDFium document used sequentially by one worker thread."""

    def __init__(self, pdf_path: Path) -> None:
        pdfium = _load_pdfium()
        self._path = Path(pdf_path)
        try:
            self._document = pdfium.PdfDocument(self._path)
        except Exception as exc:
            raise PdfValidationError(_friendly_open_error(self._path, exc)) from exc
        try:
            self._forms_initialized = bool(self._document.init_forms())
        except Exception:
            # Static page appearances still render when a form environment is
            # unavailable (for example unsupported XFA documents).
            self._forms_initialized = False
        self._closed = False

    @property
    def page_count(self) -> int:
        return len(self._document)

    def render_page(self, zero_based_page_index: int, dpi: int) -> RenderedPage:
        if self._closed:
            raise PdfExportError("The PDF document is already closed.")
        if zero_based_page_index < 0 or zero_based_page_index >= self.page_count:
            raise PdfExportError(f"Page index {zero_based_page_index} is outside the document.")
        if dpi not in {150, 200, 300}:
            raise PdfExportError(f"Unsupported DPI value: {dpi}")

        page = self._document[zero_based_page_index]
        try:
            width_points, height_points = page.get_size()
            scale = dpi / 72.0
            width_pixels = math.ceil(abs(width_points) * scale)
            height_pixels = math.ceil(abs(height_points) * scale)
            if (
                width_pixels < 1
                or height_pixels < 1
                or width_pixels > _MAX_BITMAP_AXIS
                or height_pixels > _MAX_BITMAP_AXIS
                or width_pixels * height_pixels > _MAX_BITMAP_PIXELS
            ):
                raise PdfExportError(
                    f"Page {zero_based_page_index + 1} would render at "
                    f"{width_pixels} x {height_pixels} pixels, exceeding the safe bitmap limit."
                )

            bitmap = page.render(
                scale=scale,
                rotation=0,
                crop=(0, 0, 0, 0),
                draw_annots=True,
                maybe_alpha=True,
                rev_byteorder=True,
            )
            return RenderedPage(
                page_number=zero_based_page_index + 1,
                width=int(bitmap.width),
                height=int(bitmap.height),
                payload=bitmap,
            )
        except PdfExportError:
            raise
        except MemoryError as exc:
            raise PdfExportError(
                f"Insufficient memory while rendering page {zero_based_page_index + 1}."
            ) from exc
        except Exception as exc:
            raise PdfExportError(
                f"PDF renderer failed on page {zero_based_page_index + 1}: {exc}"
            ) from exc
        finally:
            page.close()

    def close(self) -> None:
        if not self._closed:
            self._document.close()
            self._forms_initialized = False
            self._closed = True

    def __enter__(self) -> PdfiumDocumentSession:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


class PdfiumPageRenderer:
    """Validate and render local PDF documents through PDFium."""

    def get_document_info(self, pdf_path: Path) -> PdfDocumentInfo:
        path = Path(pdf_path)
        if not path.exists() or not path.is_file():
            raise PdfValidationError(f"PDF file does not exist: {path}")

        try:
            with path.open("rb") as handle:
                header = handle.read(1024)
        except OSError as exc:
            raise PdfValidationError(f"Could not read {path.name}: {exc}") from exc
        if b"%PDF-" not in header:
            raise PdfValidationError(f"{path.name} is not an actual PDF file.")

        stat = path.stat()
        with self.open_document(path) as document:
            page_count = document.page_count
            if page_count < 1:
                raise PdfValidationError(f"{path.name} contains no pages.")
        return PdfDocumentInfo(
            path=path.resolve(),
            page_count=page_count,
            file_size=stat.st_size,
            modified_ns=stat.st_mtime_ns,
        )

    def open_document(self, pdf_path: Path) -> PdfiumDocumentSession:
        return PdfiumDocumentSession(Path(pdf_path))


def _friendly_open_error(path: Path, exc: Exception) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    lowered = message.lower()
    if "password" in lowered:
        return f"{path.name} is password-protected or has an incorrect password."
    if "security" in lowered or "encrypt" in lowered:
        return f"{path.name} uses unsupported encryption."
    if "access" in lowered or "permission" in lowered:
        return f"Could not access {path.name}: {message}"
    return f"Could not open {path.name} as a PDF: {message}"
