"""UTF-8 JSON export for reconciled PDF conversion results."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app.domain.pdf_export_models import BatchConversionResult


class JsonPdfConversionReportExporter:
    """Write complete batch and page result data atomically."""

    def export_json(self, result: BatchConversionResult, destination: Path) -> Path:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = self._to_dict(result)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.stem}-",
            suffix=".json.tmp",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, destination)
            return destination
        finally:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _to_dict(result: BatchConversionResult) -> dict[str, object]:
        request = result.request
        return {
            "schema_version": 1,
            "job_id": result.job_id,
            "batch_status": result.status.value,
            "batch_start_time": result.started_at.isoformat(),
            "batch_end_time": result.ended_at.isoformat(),
            "elapsed_seconds": result.elapsed_seconds,
            "dpi": request.dpi,
            "selected_overwrite_policy": request.selected_overwrite_policy.value,
            "effective_overwrite_policy": request.effective_overwrite_policy.value,
            "destination_folder": str(request.destination),
            "total_pdfs": result.total_pdfs,
            "total_declared_pages": result.total_declared_pages,
            "successful_pages": result.successful_pages,
            "skipped_pages": result.skipped_pages,
            "failed_pages": result.failed_pages,
            "cancelled_pages": result.cancelled_pages,
            "log_file": str(result.log_file),
            "warnings": list(result.warnings),
            "errors": list(result.errors),
            "pdf_results": [
                {
                    "source_pdf": str(pdf.source_pdf),
                    "output_directory": str(pdf.output_directory) if pdf.output_directory else None,
                    "validated_page_count": pdf.validated_page_count,
                    "declared_page_count": pdf.declared_page_count,
                    "status": pdf.status.value,
                    "started_at": pdf.started_at.isoformat(),
                    "ended_at": pdf.ended_at.isoformat(),
                    "elapsed_seconds": pdf.elapsed_seconds,
                    "successful_pages": pdf.successful_pages,
                    "skipped_pages": pdf.skipped_pages,
                    "failed_pages": pdf.failed_pages,
                    "cancelled_pages": pdf.cancelled_pages,
                    "page_ledger_complete": pdf.has_complete_page_ledger,
                    "expected_page_numbers": list(range(1, pdf.declared_page_count + 1)),
                    "output_files_created_during_run": [
                        str(path) for path in pdf.output_files_created_during_run
                    ],
                    "warnings": list(pdf.warnings),
                    "errors": list(pdf.errors),
                    "page_results": [
                        {
                            "page_number": page.page_number,
                            "status": page.status.value,
                            "output_path": str(page.output_path) if page.output_path else None,
                            "byte_size": page.byte_size,
                            "error_type": page.error_type,
                            "error_message": page.error_message,
                        }
                        for page in pdf.page_results
                    ],
                }
                for pdf in result.pdf_results
            ],
        }
