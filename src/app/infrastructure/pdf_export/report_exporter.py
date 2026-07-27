"""UTF-8 JSON export for reconciled PDF conversion results."""

from __future__ import annotations

from pathlib import Path

from app.domain.pdf_export_models import BatchConversionResult
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter


class JsonPdfConversionReportExporter:
    """Write complete batch and page result data atomically."""

    def __init__(self, writer: AtomicFileWriter | None = None) -> None:
        self._writer = writer or AtomicFileWriter()

    def export_json(self, result: BatchConversionResult, destination: Path) -> Path:
        return self._writer.write_json(Path(destination), self._to_dict(result))

    @staticmethod
    def _to_dict(result: BatchConversionResult) -> dict[str, object]:
        request = result.request
        return {
            "schema_version": 3,
            "job_id": result.job_id,
            "batch_status": result.status.value,
            "batch_start_time": result.started_at.isoformat(),
            "batch_end_time": result.ended_at.isoformat(),
            "elapsed_seconds": result.elapsed_seconds,
            "dpi": request.dpi,
            "image_format": request.image_format.value,
            "image_extension": request.image_format.extension,
            "stitched_image_format": request.stitching.resolved_image_format(
                request.image_format
            ).value,
            "lossless": True,
            "png_compression_enabled": request.compression.enabled,
            "png_compression_level": request.compression.compression_level,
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
                    "stitching_enabled": pdf.stitching.enabled,
                    "stitching_status": pdf.stitching.status.value,
                    "stitched_image_path": (
                        str(pdf.stitching.output_path)
                        if pdf.stitching.output_path else None
                    ),
                    "stitched_width": pdf.stitching.width,
                    "stitched_height": pdf.stitching.height,
                    "stitched_file_size_bytes": pdf.stitching.file_size_bytes,
                    "estimated_stitched_pixel_count": (
                        pdf.stitching.estimated_pixel_count
                    ),
                    "estimated_stitched_memory_bytes": (
                        pdf.stitching.estimated_memory_bytes
                    ),
                    "page_spacing_px": pdf.stitching.page_spacing_px,
                    "normalized_page_widths": (
                        pdf.stitching.normalized_page_widths
                    ),
                    "stitching_warnings": list(pdf.stitching.warnings),
                    "stitching_error_message": pdf.stitching.error_message,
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
