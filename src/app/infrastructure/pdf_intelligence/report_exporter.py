"""Portable batch report serialization."""

from __future__ import annotations

from pathlib import Path

from app.domain.pdf_intelligence_models import PdfIntelligenceBatchResult
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.pdf_intelligence.package_writer import _page_payload


class PdfIntelligenceReportExporter:
    def __init__(self, writer: AtomicFileWriter | None = None) -> None:
        self._writer = writer or AtomicFileWriter()

    def export(self, result: PdfIntelligenceBatchResult, destination: Path) -> Path:
        return self._writer.write_json(destination, self.to_dict(result))

    @staticmethod
    def to_dict(result: PdfIntelligenceBatchResult) -> dict[str, object]:
        return {
            "schema_version": 1,
            "job_id": result.job_id,
            "operation": result.operation.value,
            "status": result.status.value,
            "started_at": result.started_at.isoformat(),
            "completed_at": result.completed_at.isoformat(),
            "elapsed_seconds": (
                result.completed_at - result.started_at
            ).total_seconds(),
            "log_file": str(result.log_file),
            "cancelled": result.cancelled,
            "warnings": list(result.warnings),
            "errors": list(result.errors),
            "documents": [
                {
                    "source_pdf": str(document.source_pdf),
                    "status": document.status.value,
                    "output_directory": (
                        str(document.output_directory)
                        if document.output_directory
                        else None
                    ),
                    "ocr_available": document.ocr_available,
                    "ocr_used": document.ocr_used,
                    "generated_files": [
                        str(path) for path in document.generated_files
                    ],
                    "classification": (
                        document.analysis.classification.value
                        if document.analysis
                        else None
                    ),
                    "page_count": (
                        document.analysis.page_count if document.analysis else 0
                    ),
                    "page_ledger_complete": (
                        document.analysis.page_ledger_complete
                        if document.analysis
                        else False
                    ),
                    "pages": (
                        [_page_payload(page) for page in document.analysis.pages]
                        if document.analysis
                        else []
                    ),
                    "warnings": list(document.warnings),
                    "errors": list(document.errors),
                }
                for document in result.documents
            ],
        }
