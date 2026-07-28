from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, features

from app.domain.enums import PdfExportOverwritePolicy, StitchingStatus
from app.domain.pdf_export_models import (
    ImageOutputFormat, PngCompressionOptions, StitchingOptions,
)
from app.infrastructure.pdf_export.page_image_stitcher import (
    PageImageStitcher,
    estimate_stitched_size,
)


def _image(path: Path, size: tuple[int, int], color: str) -> None:
    with Image.new("RGB", size, color) as image:
        image.save(path, "PNG")


class PageImageStitcherTests(unittest.TestCase):
    def test_estimate_normalizes_width_without_distorting_aspect_ratio(self) -> None:
        self.assertEqual(
            estimate_stitched_size(((10, 20), (20, 10)), 5, True), (20, 55)
        )
        self.assertEqual(
            estimate_stitched_size(((10, 20), (20, 10)), 5, False), (20, 35)
        )

    def test_success_preserves_input_page_order_and_mixed_widths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = (
                root / "page_001.png",
                root / "page_002.png",
                root / "page_003.png",
            )
            _image(paths[0], (10, 10), "red")
            _image(paths[1], (20, 10), "green")
            _image(paths[2], (10, 5), "blue")
            output = root / "source_stitched.png"
            result = PageImageStitcher().stitch_pages(
                paths,
                output,
                StitchingOptions(enabled=True, page_spacing_px=2),
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(result.status, StitchingStatus.SUCCESS)
            self.assertEqual((result.width, result.height), (20, 44))
            self.assertGreater(result.file_size_bytes, 0)
            with Image.open(output) as stitched:
                self.assertEqual(stitched.size, (20, 44))
                self.assertGreater(stitched.getpixel((10, 2))[0], 200)
                self.assertGreater(stitched.getpixel((10, 23))[1], 50)
                self.assertGreater(stitched.getpixel((10, 39))[2], 200)

    def test_missing_and_corrupt_images_fail_without_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "stitched.png"
            missing = PageImageStitcher().stitch_pages(
                (root / "missing.png",),
                output,
                StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(missing.status, StitchingStatus.FAILED)
            corrupt = root / "corrupt.png"
            corrupt.write_bytes(b"not-png")
            result = PageImageStitcher().stitch_pages(
                (corrupt,),
                output,
                StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(result.status, StitchingStatus.FAILED)
            self.assertFalse(output.exists())

    def test_skip_and_overwrite_policies_are_respected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "page.png"
            output = root / "stitched.png"
            _image(page, (4, 4), "red")
            output.write_bytes(b"existing")
            skipped = PageImageStitcher().stitch_pages(
                (page,), output, StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(skipped.status, StitchingStatus.SKIPPED_EXISTING)
            self.assertEqual(output.read_bytes(), b"existing")
            overwritten = PageImageStitcher().stitch_pages(
                (page,), output, StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.OVERWRITE,
            )
            self.assertEqual(overwritten.status, StitchingStatus.SUCCESS)
            with Image.open(output) as image:
                self.assertEqual(image.size, (4, 4))

    def test_cancellation_leaves_no_partial_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "page.png"
            _image(page, (5, 5), "red")
            output = root / "stitched.png"
            cancelled = False

            def progress(message: str, current: int, total: int) -> None:
                nonlocal cancelled
                if message == "Creating stitched image":
                    cancelled = True

            result = PageImageStitcher().stitch_pages(
                (page,), output, StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.SKIP,
                progress_callback=progress,
                is_cancelled=lambda: cancelled,
            )
            self.assertEqual(result.status, StitchingStatus.CANCELLED)
            self.assertFalse(output.exists())
            self.assertEqual(list(root.glob("*.tmp.png")), [])

    def test_warning_and_hard_pixel_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = root / "page.png"
            _image(page, (10, 10), "white")
            warning = PageImageStitcher().stitch_pages(
                (page,), root / "warning.png",
                StitchingOptions(
                    enabled=True, warn_pixel_threshold=50, max_pixel_threshold=150
                ),
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(warning.status, StitchingStatus.SUCCESS)
            self.assertTrue(warning.warnings)
            failed = PageImageStitcher().stitch_pages(
                (page,), root / "failed.png",
                StitchingOptions(
                    enabled=True, warn_pixel_threshold=20, max_pixel_threshold=50
                ),
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(failed.status, StitchingStatus.FAILED)
            self.assertFalse((root / "failed.png").exists())

    def test_generated_output_uses_configured_limit_during_verification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = tuple(root / f"page_{index}.png" for index in range(3))
            for path in paths:
                _image(path, (5, 5), "white")
            original_limit = Image.MAX_IMAGE_PIXELS
            try:
                # Each source is below this Pillow limit, but the combined image
                # exceeds Pillow's hard 2x threshold while remaining below ours.
                Image.MAX_IMAGE_PIXELS = 30
                result = PageImageStitcher().stitch_pages(
                    paths, root / "stitched.png",
                    StitchingOptions(
                        enabled=True, page_spacing_px=0,
                        warn_pixel_threshold=70, max_pixel_threshold=100,
                    ),
                    PdfExportOverwritePolicy.SKIP,
                )
                self.assertEqual(result.status, StitchingStatus.SUCCESS)
                self.assertEqual(Image.MAX_IMAGE_PIXELS, 30)
            finally:
                Image.MAX_IMAGE_PIXELS = original_limit

    def test_maximum_lossless_compression_applies_to_stitched_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); page = root / "page.png"
            _image(page, (600, 600), "white")
            standard = PageImageStitcher().stitch_pages(
                (page,), root / "standard.png", StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.SKIP,
            )
            compressed = PageImageStitcher().stitch_pages(
                (page,), root / "compressed.png", StitchingOptions(enabled=True),
                PdfExportOverwritePolicy.SKIP,
                PngCompressionOptions(enabled=True),
            )
            self.assertEqual(compressed.status, StitchingStatus.SUCCESS)
            self.assertLessEqual(compressed.file_size_bytes, standard.file_size_bytes)

    @unittest.skipUnless(features.check("webp"), "Pillow WebP support is unavailable")
    def test_png_pages_can_produce_independent_lossless_webp_stitch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); first = root / "first.png"; second = root / "second.png"
            with Image.new("RGB", (20, 10), "red") as image:
                image.save(first, "PNG")
            with Image.new("RGB", (20, 10), "blue") as image:
                image.save(second, "PNG")
            output = root / "stitched.webp"
            result = PageImageStitcher().stitch_pages(
                (first, second), output,
                StitchingOptions(enabled=True, page_spacing_px=0),
                PdfExportOverwritePolicy.SKIP,
                output_format=ImageOutputFormat.WEBP_LOSSLESS,
            )
            self.assertEqual(result.status, StitchingStatus.SUCCESS)
            with Image.open(output) as stitched:
                self.assertEqual(stitched.format, "WEBP")
                self.assertGreater(stitched.getpixel((10, 2))[0], 200)
                self.assertGreater(stitched.getpixel((10, 17))[2], 200)

    @unittest.skipUnless(features.check("webp"), "Pillow WebP support is unavailable")
    def test_webp_stitch_downscales_to_format_dimension_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); page = root / "tall.png"
            _image(page, (20, 9000), "white")
            result = PageImageStitcher().stitch_pages(
                (page, page), root / "stitched.webp",
                StitchingOptions(enabled=True, page_spacing_px=0),
                PdfExportOverwritePolicy.SKIP,
                output_format=ImageOutputFormat.WEBP_LOSSLESS,
            )
            self.assertEqual(result.status, StitchingStatus.SUCCESS)
            self.assertLessEqual(max(result.width, result.height), 16_383)
            self.assertTrue(any("downscaled" in item for item in result.warnings))
            with Image.open(root / "stitched.webp") as stitched:
                self.assertEqual(stitched.format, "WEBP")
                self.assertLessEqual(max(stitched.size), 16_383)


if __name__ == "__main__":
    unittest.main()
