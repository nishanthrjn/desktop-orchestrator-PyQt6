from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from app.application.services.active_operation_registry import ActiveOperationRegistry
from app.application.services.pdf_intelligence_config import PdfIntelligenceConfig
from app.application.use_cases.run_pdf_intelligence import RunPdfIntelligenceUseCase
from app.domain.errors import DomainError, OperationBusyError
from app.domain.pdf_intelligence_models import (
    PdfIntelligenceOperation,
    PdfIntelligenceRequest,
)
from app.infrastructure.logging.log_paths import LogPathStrategy


class NeverCalledService:
    def run(self, *args: object, **kwargs: object) -> object:
        raise AssertionError("Invalid requests must not reach the service")


class PdfIntelligenceUseCaseTests(unittest.TestCase):
    def test_rejects_empty_request(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            use_case = RunPdfIntelligenceUseCase(
                service=NeverCalledService(),
                active_operations=ActiveOperationRegistry(),
                log_paths=LogPathStrategy(Path(directory)),
                logger=logging.getLogger("test.pdf-intelligence-use-case"),
            )
            with self.assertRaises(DomainError):
                use_case.execute(
                    PdfIntelligenceRequest(
                        sources=(),
                        destination=None,
                        config=PdfIntelligenceConfig(),
                        operation=PdfIntelligenceOperation.ANALYZE,
                    ),
                    lambda event: None,
                )

    def test_shared_registry_prevents_concurrent_start(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            registry = ActiveOperationRegistry()
            operation_id = registry.activate(lambda: True)
            use_case = RunPdfIntelligenceUseCase(
                service=NeverCalledService(),
                active_operations=registry,
                log_paths=LogPathStrategy(Path(directory)),
                logger=logging.getLogger("test.pdf-intelligence-use-case"),
            )
            # A non-empty request reaches activation before the fake service.
            from app.domain.pdf_export_models import PdfDocumentInfo

            source = Path(directory) / "source.pdf"
            source.write_bytes(b"%PDF")
            request = PdfIntelligenceRequest(
                sources=(
                    PdfDocumentInfo(
                        path=source,
                        page_count=1,
                        file_size=4,
                        modified_ns=source.stat().st_mtime_ns,
                    ),
                ),
                destination=None,
                config=PdfIntelligenceConfig(),
                operation=PdfIntelligenceOperation.ANALYZE,
            )
            try:
                with self.assertRaises(OperationBusyError):
                    use_case.execute(request, lambda event: None)
            finally:
                registry.clear(operation_id)


if __name__ == "__main__":
    unittest.main()
