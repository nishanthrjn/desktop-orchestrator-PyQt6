from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import logging

from app.application.services.pdf2md_config import MergeConfig, SortConfig
from app.infrastructure.pdf2md.merger import MarkdownMerger

_logger = logging.getLogger("test_merger")


def _make_merger() -> MarkdownMerger:
    return MarkdownMerger(logger=_logger)


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


class MergerDiscoveryTests(unittest.TestCase):
    def test_excludes_output_file_from_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "a.md", "# A\nContent A.")
            _write(root / "b.md", "# B\nContent B.")
            out = root / "combined.md"
            cfg = MergeConfig(output_filename="combined.md", toc=False, insert_separators=False)
            result = _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertNotIn("## combined", combined)
            self.assertIn("## a", combined)
            self.assertIn("## b", combined)

    def test_empty_directory_returns_zero_input_count(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out = root / "combined.md"
            cfg = MergeConfig(output_filename="combined.md")
            result = _make_merger().merge(root, out, cfg)
            self.assertEqual(result.input_count, 0)
            self.assertTrue(result.succeeded)


class MergerSortingTests(unittest.TestCase):
    def test_filename_sort_order(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "c.md", "# C")
            _write(root / "a.md", "# A")
            _write(root / "b.md", "# B")
            out = root / "out.md"
            cfg = MergeConfig(
                output_filename="out.md",
                toc=False,
                insert_separators=False,
                sort=SortConfig(by="filename"),
            )
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            pos_a = combined.index("## a")
            pos_b = combined.index("## b")
            pos_c = combined.index("## c")
            self.assertLess(pos_a, pos_b)
            self.assertLess(pos_b, pos_c)

    def test_custom_order(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "first.md", "# First")
            _write(root / "second.md", "# Second")
            _write(root / "third.md", "# Third")
            out = root / "out.md"
            cfg = MergeConfig(
                output_filename="out.md",
                toc=False,
                insert_separators=False,
                sort=SortConfig(by="custom", custom_order=("third", "first", "second")),
            )
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            pos_third = combined.index("## third")
            pos_first = combined.index("## first")
            pos_second = combined.index("## second")
            self.assertLess(pos_third, pos_first)
            self.assertLess(pos_first, pos_second)


class MergerCircularDetectionTests(unittest.TestCase):
    def test_output_file_excluded_from_inputs(self) -> None:
        """Output file is excluded from discovery; merge must succeed and overwrite it."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out = root / "combined.md"
            _write(out, "# old content - should be replaced")
            _write(root / "other.md", "# Other\nContent.")
            cfg = MergeConfig(output_filename="combined.md", toc=False, insert_separators=False)
            result = _make_merger().merge(root, out, cfg)
            self.assertTrue(result.succeeded)
            self.assertEqual(result.input_count, 1)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("## other", combined)
            self.assertNotIn("old content", combined)


class MergerHeadingNormalizationTests(unittest.TestCase):
    def test_headings_shifted_by_two(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "doc.md", "# Introduction\n\nSome text.\n\n## Sub\n\nMore.")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False, insert_separators=False)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("### Introduction", combined)
            self.assertIn("#### Sub", combined)
            self.assertNotIn("\n# Introduction", combined)

    def test_headings_inside_code_blocks_not_modified(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            content = "# Real heading\n\n```\n# not a heading\n## also not\n```\n"
            _write(root / "doc.md", content)
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False, insert_separators=False)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("# not a heading", combined)
            self.assertIn("## also not", combined)
            self.assertIn("### Real heading", combined)


class MergerTocTests(unittest.TestCase):
    def test_toc_generated_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "doc.md", "# Hello\nContent.")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=True, toc_depth=3)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("Table of Contents", combined)
            self.assertIn("[doc]", combined)

    def test_toc_not_generated_when_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "doc.md", "# Hello\nContent.")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertNotIn("Table of Contents", combined)


class MergerSeparatorTests(unittest.TestCase):
    def test_separator_inserted_between_sections(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "a.md", "# A\nContent A.")
            _write(root / "b.md", "# B\nContent B.")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False, insert_separators=True)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("---", combined)

    def test_no_separator_when_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "a.md", "# A\nContent A.")
            _write(root / "b.md", "# B\nContent B.")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False, insert_separators=False)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertNotIn("\n---\n", combined)


class MergerAssetTests(unittest.TestCase):
    def test_image_copied_and_link_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            img = root / "diagram.png"
            img.write_bytes(b"\x89PNG")
            _write(root / "doc.md", "# Doc\n\n![Diagram](diagram.png)\n")
            out = root / "out.md"
            cfg = MergeConfig(
                output_filename="out.md",
                toc=False,
                insert_separators=False,
                asset_handling="copy",
                asset_dir="assets",
            )
            result = _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("assets/", combined)
            self.assertTrue((root / "assets" / "diagram.png").exists())
            self.assertEqual(result.copied_assets, 1)
            self.assertEqual(result.missing_assets, 0)

    def test_missing_image_increments_missing_count(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "doc.md", "# Doc\n\n![Missing](ghost.png)\n")
            out = root / "out.md"
            cfg = MergeConfig(
                output_filename="out.md",
                toc=False,
                insert_separators=False,
                asset_handling="copy",
                asset_dir="assets",
            )
            result = _make_merger().merge(root, out, cfg)
            self.assertEqual(result.missing_assets, 1)
            self.assertEqual(result.copied_assets, 0)

    def test_duplicate_image_filenames_renamed(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sub = root / "sub"
            sub.mkdir()

            (root / "image.png").write_bytes(b"\x89PNG\x01")
            (sub / "image.png").write_bytes(b"\x89PNG\x02")

            _write(root / "doc1.md", "# D1\n![A](image.png)\n")
            _write(root / "doc2.md", f"# D2\n![B](sub/image.png)\n")

            out = root / "out.md"
            cfg = MergeConfig(
                output_filename="out.md",
                toc=False,
                insert_separators=False,
                asset_handling="copy",
                asset_dir="assets",
            )
            result = _make_merger().merge(root, out, cfg)
            assets_dir = root / "assets"
            asset_files = list(assets_dir.iterdir())
            names = {f.name for f in asset_files}
            self.assertEqual(len(names), 2)
            self.assertEqual(result.copied_assets, 2)

    def test_md_link_warning_added(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "doc.md", "# Doc\n\n[See other](./other.md)\n")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False, insert_separators=False)
            result = _make_merger().merge(root, out, cfg)
            self.assertTrue(
                any("other.md" in w or ".md" in w for w in result.warnings),
                f"Expected .md link warning in {result.warnings}",
            )

    def test_absolute_url_image_not_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root / "doc.md", "# Doc\n\n![Remote](https://example.com/image.png)\n")
            out = root / "out.md"
            cfg = MergeConfig(output_filename="out.md", toc=False, insert_separators=False)
            _make_merger().merge(root, out, cfg)
            combined = out.read_text(encoding="utf-8")
            self.assertIn("https://example.com/image.png", combined)


if __name__ == "__main__":
    unittest.main()
