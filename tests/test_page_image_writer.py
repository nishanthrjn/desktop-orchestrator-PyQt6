from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, features

from app.domain.pdf_export_models import (
    ImageOutputFormat, PngCompressionOptions, RenderedPage,
)
from app.infrastructure.pdf_export.page_image_writer import AtomicPngWriter


class Bitmap:
    def __init__(self, image: Image.Image) -> None:
        self._image = image

    def to_pil(self) -> Image.Image:
        return self._image.copy()


class AtomicPngWriterCompressionTests(unittest.TestCase):
    def test_maximum_compression_is_lossless_and_not_larger_than_standard(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with Image.new("RGB", (600, 600), "white") as source:
                page = RenderedPage(1, 600, 600, Bitmap(source))
                standard = root / "standard.png"
                compressed = root / "compressed.png"
                standard_size = AtomicPngWriter().write_png(
                    page, standard, overwrite=False
                )
                compressed_size = AtomicPngWriter().write_png(
                    page, compressed, overwrite=False,
                    compression=PngCompressionOptions(enabled=True),
                )
            self.assertLessEqual(compressed_size, standard_size)
            with Image.open(standard) as first, Image.open(compressed) as second:
                self.assertEqual(first.size, second.size)
                self.assertEqual(first.mode, second.mode)
                self.assertEqual(first.tobytes(), second.tobytes())

    def test_compression_level_validation(self) -> None:
        with self.assertRaises(ValueError):
            PngCompressionOptions(enabled=True, compression_level=10)

    @unittest.skipUnless(features.check("webp"), "Pillow WebP support is unavailable")
    def test_webp_lossless_round_trip_preserves_pixels(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with Image.new("RGBA", (64, 64), (12, 34, 56, 128)) as source:
                page = RenderedPage(1, 64, 64, Bitmap(source))
                output = root / "page.webp"
                AtomicPngWriter().write_png(
                    page, output, overwrite=False,
                    image_format=ImageOutputFormat.WEBP_LOSSLESS,
                )
                expected = source.tobytes()
            with Image.open(output) as result:
                self.assertEqual(result.format, "WEBP")
                self.assertEqual(result.mode, "RGBA")
                self.assertEqual(result.tobytes(), expected)


if __name__ == "__main__":
    unittest.main()
