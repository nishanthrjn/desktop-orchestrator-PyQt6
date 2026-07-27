from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.services.pdf_export_file_naming import OutputPathPlanner
from app.application.services.pdf_export_service import PdfExportService
from app.domain.enums import (
    PdfBatchStatus,
    PdfExportOverwritePolicy,
    PdfFileStatus,
    PdfPageStatus,
    StitchingStatus,
)
from app.domain.pdf_export_models import (
    PdfConversionRequest,
    PdfDocumentInfo,
    ImageOutputFormat,
    PngCompressionOptions,
    RenderedPage,
    StitchingOptions,
    StitchingResult,
)
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.operation_log_writer import OperationLogWriter


class FakePayload:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeSession:
    def __init__(self, page_count: int, failing_pages: set[int] | None = None) -> None:
        self._page_count = page_count
        self.failing_pages = failing_pages or set()
        self.payloads: list[FakePayload] = []
        self.closed = False

    @property
    def page_count(self) -> int:
        return self._page_count

    def render_page(self, zero_based_page_index: int, dpi: int) -> RenderedPage:
        page_number = zero_based_page_index + 1
        if page_number in self.failing_pages:
            raise RuntimeError(f"render failed on {page_number}")
        payload = FakePayload()
        self.payloads.append(payload)
        return RenderedPage(page_number, 100, 100, payload)

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


class FakeRenderer:
    def __init__(self, page_count: int, failing_pages: set[int] | None = None) -> None:
        self.session = FakeSession(page_count, failing_pages)

    def open_document(self, path: Path) -> FakeSession:
        return self.session


class ContinueAfterFailureRenderer:
    def __init__(self) -> None:
        self.good_session = FakeSession(1)

    def open_document(self, path: Path) -> FakeSession:
        if path.name == "bad.pdf":
            raise RuntimeError("corrupted after validation")
        return self.good_session


class FakeWriter:
    def __init__(self) -> None:
        self.compressions: list[PngCompressionOptions | None] = []
        self.image_formats: list[ImageOutputFormat] = []

    def write_png(
        self, rendered_page: RenderedPage, destination: Path, *, overwrite: bool,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
    ) -> int:
        self.compressions.append(compression)
        self.image_formats.append(image_format)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and not overwrite:
            raise FileExistsError(str(destination))
        destination.write_bytes(b"fake-png")
        return destination.stat().st_size


class VanishingWriter(FakeWriter):
    def write_png(
        self, rendered_page: RenderedPage, destination: Path, *, overwrite: bool,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
    ) -> int:
        size = super().write_png(
            rendered_page, destination, overwrite=overwrite, compression=compression,
            image_format=image_format,
        )
        destination.unlink()
        return size


class FailingStitcher:
    def stitch_pages(self, *args: object, **kwargs: object) -> StitchingResult:
        return StitchingResult(
            True, StitchingStatus.FAILED, error_message="simulated stitch failure"
        )


class RecordingStitcher:
    def __init__(self) -> None:
        self.output_path: Path | None = None
        self.image_format: ImageOutputFormat | None = None
        self.output_format: ImageOutputFormat | None = None

    def stitch_pages(self, *args: object, **kwargs: object) -> StitchingResult:
        self.output_path = args[1]
        self.image_format = kwargs.get("image_format")
        self.output_format = kwargs.get("output_format")
        return StitchingResult(
            True, StitchingStatus.SUCCESS, output_path=self.output_path
        )


class PdfExportServiceTests(unittest.TestCase):
    def _run(
        self,
        root: Path,
        *,
        page_count: int = 3,
        failing_pages: set[int] | None = None,
        policy: PdfExportOverwritePolicy = PdfExportOverwritePolicy.SKIP,
        cancel_after_checks: int | None = None,
        writer: object | None = None,
        validated_page_count: int | None = None,
        delete_source_after_validation: bool = False,
        stitching: StitchingOptions | None = None,
        stitcher: object | None = None,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
    ):
        source = root / "source.pdf"
        source.write_bytes(b"%PDF-fake")
        stat = source.stat()
        info = PdfDocumentInfo(
            source,
            validated_page_count if validated_page_count is not None else page_count,
            stat.st_size,
            stat.st_mtime_ns,
        )
        if delete_source_after_validation:
            source.unlink()
        request = PdfConversionRequest(
            sources=(info,),
            destination=root / "out",
            dpi=200,
            selected_overwrite_policy=policy,
            effective_overwrite_policy=(
                PdfExportOverwritePolicy.SKIP
                if policy == PdfExportOverwritePolicy.ASK
                else policy
            ),
            stitching=stitching or StitchingOptions(),
            compression=compression or PngCompressionOptions(),
            image_format=image_format,
        )
        request.destination.mkdir(exist_ok=True)
        renderer = FakeRenderer(page_count, failing_pages)
        service = PdfExportService(
            renderer=renderer,
            writer=writer or FakeWriter(),
            output_planner=OutputPathPlanner(),
            log_writer=OperationLogWriter(LocalFileSystem()),
            logger=logging.getLogger("test.pdf-export"),
            stitcher=stitcher,
        )
        checks = 0

        def is_cancelled() -> bool:
            nonlocal checks
            checks += 1
            return cancel_after_checks is not None and checks > cancel_after_checks

        result = service.convert(
            request,
            job_id="test1234",
            log_file=root / "job.log",
            on_event=lambda event: None,
            is_cancelled=is_cancelled,
        )
        return result, renderer

    def test_compression_option_reaches_every_page_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            writer = FakeWriter()
            result, _ = self._run(
                Path(directory), page_count=2, writer=writer,
                compression=PngCompressionOptions(enabled=True),
            )
            self.assertEqual(result.successful_pages, 2)
            self.assertEqual(len(writer.compressions), 2)
            self.assertTrue(all(item and item.enabled for item in writer.compressions))

    def test_webp_format_reaches_writes_and_uses_webp_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            writer = FakeWriter()
            result, _ = self._run(
                Path(directory), page_count=2, writer=writer,
                image_format=ImageOutputFormat.WEBP_LOSSLESS,
            )
            pages = result.pdf_results[0].page_results
            self.assertTrue(all(item.output_path.suffix == ".webp" for item in pages))
            self.assertEqual(
                writer.image_formats,
                [ImageOutputFormat.WEBP_LOSSLESS, ImageOutputFormat.WEBP_LOSSLESS],
            )

    def test_png_pages_can_request_an_independent_webp_stitched_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stitcher = RecordingStitcher()
            result, _ = self._run(
                Path(directory), page_count=2,
                stitching=StitchingOptions(
                    enabled=True,
                    stitched_image_format=ImageOutputFormat.WEBP_LOSSLESS,
                ),
                stitcher=stitcher,
                image_format=ImageOutputFormat.PNG,
            )
            self.assertEqual(result.successful_pages, 2)
            self.assertTrue(all(
                page.output_path.suffix == ".png"
                for page in result.pdf_results[0].page_results
            ))
            self.assertEqual(stitcher.output_path.suffix, ".webp")
            self.assertEqual(stitcher.image_format, ImageOutputFormat.PNG)
            self.assertEqual(
                stitcher.output_format, ImageOutputFormat.WEBP_LOSSLESS
            )

    def test_full_success_requires_continuous_page_ledger_and_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, renderer = self._run(Path(directory))
            pdf = result.pdf_results[0]
            self.assertEqual(result.status, PdfBatchStatus.COMPLETED_SUCCESSFULLY)
            self.assertTrue(pdf.is_fully_successful)
            self.assertEqual([page.page_number for page in pdf.page_results], [1, 2, 3])
            self.assertTrue(all(page.output_path and page.output_path.stat().st_size > 0 for page in pdf.page_results))
            self.assertTrue(renderer.session.closed)
            self.assertTrue(all(payload.closed for payload in renderer.session.payloads))

    def test_page_failure_is_never_reported_as_success(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(Path(directory), failing_pages={2})
            pdf = result.pdf_results[0]
            self.assertEqual(result.status, PdfBatchStatus.COMPLETED_WITH_FAILED_PAGES)
            self.assertEqual(pdf.status, PdfFileStatus.COMPLETED_WITH_FAILED_PAGES)
            self.assertEqual(pdf.failed_pages, 1)
            self.assertFalse(pdf.is_fully_successful)
            self.assertEqual(pdf.page_results[1].status, PdfPageStatus.FAILED)

    def test_stitch_failure_does_not_change_successful_page_export_status(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(
                Path(directory),
                page_count=2,
                stitching=StitchingOptions(enabled=True),
                stitcher=FailingStitcher(),
            )
            pdf = result.pdf_results[0]
            self.assertTrue(pdf.is_fully_successful)
            self.assertEqual(pdf.status, PdfFileStatus.COMPLETED)
            self.assertEqual(pdf.successful_pages, 2)
            self.assertEqual(pdf.stitching.status, StitchingStatus.FAILED)
            self.assertIn("simulated stitch failure", pdf.stitching.error_message)

    def test_incomplete_page_export_skips_stitching(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(
                Path(directory),
                page_count=2,
                failing_pages={2},
                stitching=StitchingOptions(enabled=True),
                stitcher=FailingStitcher(),
            )
            pdf = result.pdf_results[0]
            self.assertEqual(
                pdf.stitching.status,
                StitchingStatus.SKIPPED_DUE_TO_PAGE_FAILURES,
            )

    def test_skip_policy_records_existing_page_as_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out" / "source"
            output.mkdir(parents=True)
            (output / "source_page_001.png").write_bytes(b"existing")
            result, _ = self._run(root, policy=PdfExportOverwritePolicy.SKIP)
            pdf = result.pdf_results[0]
            self.assertEqual(pdf.status, PdfFileStatus.COMPLETED_WITH_SKIPPED_PAGES)
            self.assertEqual(pdf.skipped_pages, 1)
            self.assertFalse(pdf.is_fully_successful)

    def test_cancellation_records_every_unprocessed_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(Path(directory), page_count=4, cancel_after_checks=2)
            pdf = result.pdf_results[0]
            self.assertEqual(result.status, PdfBatchStatus.CANCELLED)
            self.assertEqual(pdf.status, PdfFileStatus.CANCELLED)
            self.assertEqual(len(pdf.page_results), 4)
            self.assertTrue(pdf.has_complete_page_ledger)
            self.assertGreater(pdf.cancelled_pages, 0)

    def test_missing_output_is_caught_by_pdf_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(Path(directory), page_count=1, writer=VanishingWriter())
            pdf = result.pdf_results[0]
            self.assertEqual(pdf.status, PdfFileStatus.COMPLETED_WITH_FAILED_PAGES)
            self.assertEqual(pdf.failed_pages, 1)
            self.assertEqual(pdf.page_results[0].error_type, "OSError")
            self.assertFalse(pdf.is_fully_successful)

    def test_overwrite_policy_replaces_expected_existing_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out" / "source"
            output.mkdir(parents=True)
            existing = output / "source_page_001.png"
            existing.write_bytes(b"old")
            result, _ = self._run(
                root,
                page_count=1,
                policy=PdfExportOverwritePolicy.OVERWRITE,
            )
            self.assertEqual(result.status, PdfBatchStatus.COMPLETED_SUCCESSFULLY)
            self.assertEqual(existing.read_bytes(), b"fake-png")

    def test_source_deleted_after_selection_fails_every_expected_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(
                Path(directory),
                page_count=3,
                delete_source_after_validation=True,
            )
            pdf = result.pdf_results[0]
            self.assertEqual(pdf.status, PdfFileStatus.FAILED)
            self.assertEqual(pdf.failed_pages, 3)
            self.assertTrue(pdf.has_complete_page_ledger)

    def test_conversion_time_page_count_is_authoritative(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(
                Path(directory),
                page_count=4,
                validated_page_count=2,
            )
            pdf = result.pdf_results[0]
            self.assertEqual(pdf.validated_page_count, 2)
            self.assertEqual(pdf.declared_page_count, 4)
            self.assertEqual(len(pdf.page_results), 4)
            self.assertTrue(pdf.is_fully_successful)

    def test_one_pdf_open_failure_does_not_stop_the_batch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out"
            output.mkdir()
            infos: list[PdfDocumentInfo] = []
            for filename in ("bad.pdf", "good.pdf"):
                path = root / filename
                path.write_bytes(b"%PDF-fake")
                stat = path.stat()
                infos.append(PdfDocumentInfo(path, 1, stat.st_size, stat.st_mtime_ns))
            service = PdfExportService(
                renderer=ContinueAfterFailureRenderer(),
                writer=FakeWriter(),
                output_planner=OutputPathPlanner(),
                log_writer=OperationLogWriter(LocalFileSystem()),
                logger=logging.getLogger("test.pdf-export-continue"),
            )
            result = service.convert(
                PdfConversionRequest(
                    sources=tuple(infos),
                    destination=output,
                    dpi=200,
                    selected_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                    effective_overwrite_policy=PdfExportOverwritePolicy.SKIP,
                ),
                job_id="continue",
                log_file=root / "continue.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )

            self.assertEqual(len(result.pdf_results), 2)
            self.assertEqual(result.pdf_results[0].status, PdfFileStatus.FAILED)
            self.assertTrue(result.pdf_results[1].is_fully_successful)
            self.assertEqual(result.status, PdfBatchStatus.COMPLETED_WITH_FAILED_PAGES)


if __name__ == "__main__":
    unittest.main()
