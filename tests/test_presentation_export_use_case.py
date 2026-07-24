from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.use_cases.run_presentation_export import RunPresentationExportUseCase
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.errors import DomainError, OperationBusyError
from app.domain.presentation_export_models import (
    PresentationOptions, PresentationRequest, PresentationSource,
)
from app.infrastructure.logging.log_paths import LogPathStrategy


class NeverCalledService:
    def run(self, *args, **kwargs):
        raise AssertionError("Service should not be called.")


class PresentationExportUseCaseTests(unittest.TestCase):
    def use_case(self, root: Path, registry: ActiveOperationRegistry | None = None,
                 service: object | None = None) -> RunPresentationExportUseCase:
        return RunPresentationExportUseCase(
            service or NeverCalledService(), registry or ActiveOperationRegistry(),
            LogPathStrategy(root / "logs"), logging.getLogger("test.pptx-use-case"),
        )

    @staticmethod
    def source(root: Path) -> PresentationSource:
        path = root / "deck.pptx"; path.write_bytes(b"pptx"); stat = path.stat()
        return PresentationSource(path, stat.st_size, stat.st_mtime_ns, 1)

    def test_rejects_empty_unresolved_and_mismatched_requests(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(DomainError):
                self.use_case(root).execute(
                    PresentationRequest((), root, PresentationOptions()), lambda event: None
                )
            source = self.source(root)
            for options in (
                PresentationOptions(
                    selected_overwrite_policy=PdfExportOverwritePolicy.ASK,
                    effective_overwrite_policy=PdfExportOverwritePolicy.ASK,
                ),
                PresentationOptions(
                    selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                    effective_overwrite_policy=PdfExportOverwritePolicy.OVERWRITE,
                ),
            ):
                with self.assertRaises(DomainError):
                    self.use_case(root).execute(
                        PresentationRequest((source,), root, options), lambda event: None
                    )

    def test_registry_exclusivity_and_token_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); registry = ActiveOperationRegistry(); source = self.source(root)
            request = PresentationRequest((source,), root, PresentationOptions())
            operation_id = registry.activate(lambda: True)
            try:
                with self.assertRaises(OperationBusyError):
                    self.use_case(root, registry).execute(request, lambda event: None)
            finally:
                registry.clear(operation_id)

            class CancellingService:
                def run(self, *args, **kwargs):
                    self.cancel_result = registry.cancel_active()
                    self.token_cancelled = kwargs["is_cancelled"]()
                    return "cancelled"

            service = CancellingService()
            result = self.use_case(root, registry, service).execute(request, lambda event: None)
            self.assertEqual(result, "cancelled")
            self.assertTrue(service.cancel_result); self.assertTrue(service.token_cancelled)
            self.assertFalse(registry.has_active_operation())


if __name__ == "__main__":
    unittest.main()
