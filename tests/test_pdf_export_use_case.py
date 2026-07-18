from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.use_cases.export_pdf_pages import ExportPdfPagesUseCase
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import OperationBusyError, PdfExportError
from app.domain.pdf_export_models import PdfConversionRequest, PdfDocumentInfo
from app.infrastructure.logging.log_paths import LogPathStrategy


class NeverCalledService:
    def convert(self, *args, **kwargs):
        raise AssertionError("Service should not be called.")


class PdfExportUseCaseValidationTests(unittest.TestCase):
    def _use_case(self, root: Path, registry: ActiveOperationRegistry | None = None) -> ExportPdfPagesUseCase:
        return ExportPdfPagesUseCase(
            NeverCalledService(),
            registry or ActiveOperationRegistry(),
            LogPathStrategy(root / "logs"),
            logging.getLogger("test.pdf-export-use-case"),
        )

    def test_rejects_empty_request_and_unresolved_ask_policy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            empty = PdfConversionRequest(
                sources=(),
                destination=root,
                dpi=200,
                selected_overwrite_policy=PdfExportOverwritePolicy.ASK,
                effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
            )
            with self.assertRaises(PdfExportError):
                self._use_case(root).execute(empty, lambda event: None)

            source = PdfDocumentInfo(root / "source.pdf", 1, 10, 1)
            unresolved = PdfConversionRequest(
                sources=(source,),
                destination=root,
                dpi=200,
                selected_overwrite_policy=PdfExportOverwritePolicy.ASK,
                effective_overwrite_policy=PdfExportOverwritePolicy.ASK,
            )
            with self.assertRaises(PdfExportError):
                self._use_case(root).execute(unresolved, lambda event: None)

    def test_rejects_mismatched_effective_policy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = PdfConversionRequest(
                sources=(PdfDocumentInfo(root / "source.pdf", 1, 10, 1),),
                destination=root,
                dpi=200,
                selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                effective_overwrite_policy=PdfExportOverwritePolicy.OVERWRITE,
            )
            with self.assertRaises(PdfExportError):
                self._use_case(root).execute(request, lambda event: None)

    def test_active_operation_registry_prevents_concurrent_start(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            registry = ActiveOperationRegistry()
            operation_id = registry.activate(lambda: True)
            request = PdfConversionRequest(
                sources=(PdfDocumentInfo(root / "source.pdf", 1, 10, 1),),
                destination=root,
                dpi=200,
                selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
            )
            try:
                with self.assertRaises(OperationBusyError):
                    self._use_case(root, registry).execute(request, lambda event: None)
            finally:
                registry.clear(operation_id)


if __name__ == "__main__":
    unittest.main()
