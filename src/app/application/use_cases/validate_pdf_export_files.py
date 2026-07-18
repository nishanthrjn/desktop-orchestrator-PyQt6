"""Validate candidate PDFs away from the Qt main thread."""

from __future__ import annotations

from pathlib import Path

from app.application.services.pdf_export_file_naming import canonical_path_key
from app.domain.pdf_export_models import PdfValidationResult
from app.domain.ports import PdfPageRenderer


class ValidatePdfExportFilesUseCase:
    """Validate actual PDF content and return exact page counts."""

    def __init__(self, renderer: PdfPageRenderer) -> None:
        self._renderer = renderer

    def execute(
        self,
        paths: tuple[Path, ...],
        existing_paths: tuple[Path, ...] = (),
    ) -> tuple[PdfValidationResult, ...]:
        known = {canonical_path_key(path) for path in existing_paths}
        results: list[PdfValidationResult] = []

        for candidate in paths:
            path = Path(candidate)
            key = canonical_path_key(path)
            if key in known:
                results.append(PdfValidationResult(path=path, is_valid=False, message="Already selected."))
                continue
            known.add(key)

            if path.suffix.lower() != ".pdf":
                results.append(PdfValidationResult(path=path, is_valid=False, message="Only PDF files are accepted."))
                continue
            try:
                info = self._renderer.get_document_info(path)
            except Exception as exc:
                results.append(PdfValidationResult(path=path, is_valid=False, message=str(exc)))
                continue
            results.append(PdfValidationResult(path=path, is_valid=True, info=info, message="Ready."))

        return tuple(results)
