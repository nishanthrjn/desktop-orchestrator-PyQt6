"""Optional local Tesseract OCR adapter."""

from __future__ import annotations

import importlib.util
import shutil

from app.domain.pdf_export_models import RenderedPage


class TesseractOcrExtractor:
    def availability(self) -> tuple[bool, str | None]:
        if importlib.util.find_spec("pytesseract") is None:
            return False, "pytesseract is not installed."
        if shutil.which("tesseract") is None:
            return False, "The local Tesseract executable is not installed or not on PATH."
        return True, None

    def extract_text(self, rendered_page: RenderedPage, languages: str) -> str:
        import pytesseract

        image = rendered_page.payload.to_pil()
        try:
            return str(pytesseract.image_to_string(image, lang=languages)).strip()
        finally:
            image.close()
