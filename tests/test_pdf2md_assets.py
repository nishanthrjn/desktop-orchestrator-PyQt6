from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import logging

from app.infrastructure.pdf2md.assets import AssetHandler

_logger = logging.getLogger("test_assets")


class AssetHandlerCopyTests(unittest.TestCase):
    def test_copies_asset_and_returns_filename(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src_md = root / "doc.md"
            src_md.write_text("# doc", encoding="utf-8")
            img = root / "image.png"
            img.write_bytes(b"\x89PNG")

            out_dir = root / "assets"
            handler = AssetHandler(out_dir, "copy", _logger)
            result = handler.resolve("image.png", src_md)

            self.assertEqual(result, "image.png")
            self.assertTrue((out_dir / "image.png").exists())

    def test_missing_asset_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src_md = root / "doc.md"
            src_md.write_text("text", encoding="utf-8")
            out_dir = root / "assets"
            handler = AssetHandler(out_dir, "copy", _logger)
            result = handler.resolve("missing.png", src_md)
            self.assertIsNone(result)

    def test_absolute_url_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src_md = root / "doc.md"
            src_md.write_text("text", encoding="utf-8")
            out_dir = root / "assets"
            handler = AssetHandler(out_dir, "copy", _logger)
            result = handler.resolve("https://example.com/image.png", src_md)
            self.assertIsNone(result)

    def test_conflict_safe_name_different_sources(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            doc1 = root / "doc1.md"
            doc1.write_text("# doc1", encoding="utf-8")
            doc2 = root / "doc2.md"
            doc2.write_text("# doc2", encoding="utf-8")

            img1 = root / "image.png"
            img1.write_bytes(b"\x89PNG\x01")
            sub = root / "sub"
            sub.mkdir()
            img2 = sub / "image.png"
            img2.write_bytes(b"\x89PNG\x02")

            out_dir = root / "assets"
            handler = AssetHandler(out_dir, "copy", _logger)

            name1 = handler.resolve("image.png", doc1)
            name2 = handler.resolve("sub/image.png", doc2)

            self.assertIsNotNone(name1)
            self.assertIsNotNone(name2)
            self.assertNotEqual(name1, name2)

    def test_same_source_resolved_twice_returns_same_name(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src_md = root / "doc.md"
            src_md.write_text("text", encoding="utf-8")
            img = root / "image.png"
            img.write_bytes(b"\x89PNG")
            out_dir = root / "assets"
            handler = AssetHandler(out_dir, "copy", _logger)
            first = handler.resolve("image.png", src_md)
            second = handler.resolve("image.png", src_md)
            self.assertEqual(first, second)
            self.assertEqual(handler.handled_count, 1)

    def test_invalid_handling_raises(self) -> None:
        with self.assertRaises(ValueError):
            AssetHandler(Path("."), "hardlink", _logger)


if __name__ == "__main__":
    unittest.main()
