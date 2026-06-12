from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.services.pdf2md_config import (
    MergeConfig,
    Pdf2MdConfig,
    Pdf2MdConfigError,
    SortConfig,
    default_config,
    load_config,
)


class DefaultConfigTests(unittest.TestCase):
    def test_returns_pdf2md_config_instance(self) -> None:
        cfg = default_config()
        self.assertIsInstance(cfg, Pdf2MdConfig)

    def test_default_engine_is_pymupdf(self) -> None:
        self.assertEqual(default_config().engine, "pymupdf")

    def test_default_merge_disabled(self) -> None:
        self.assertFalse(default_config().merge.enable)


class Pdf2MdConfigValidationTests(unittest.TestCase):
    def test_invalid_engine_raises(self) -> None:
        with self.assertRaises(ValueError):
            Pdf2MdConfig(engine="unknown_engine")

    def test_valid_marker_engine(self) -> None:
        cfg = Pdf2MdConfig(engine="marker")
        self.assertEqual(cfg.engine, "marker")


class MergeConfigValidationTests(unittest.TestCase):
    def test_valid_merge_config(self) -> None:
        cfg = MergeConfig(
            enable=True,
            output_filename="out.md",
            toc_depth=3,
            asset_handling="copy",
            asset_dir="assets",
        )
        self.assertTrue(cfg.enable)

    def test_invalid_asset_handling_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            MergeConfig(asset_handling="link")
        self.assertIn("asset_handling", str(ctx.exception))

    def test_invalid_toc_depth_zero_raises(self) -> None:
        with self.assertRaises(ValueError):
            MergeConfig(toc_depth=0)

    def test_invalid_toc_depth_seven_raises(self) -> None:
        with self.assertRaises(ValueError):
            MergeConfig(toc_depth=7)

    def test_output_filename_not_ending_md_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            MergeConfig(output_filename="combined.txt")
        self.assertIn(".md", str(ctx.exception))

    def test_asset_dir_traversal_raises(self) -> None:
        with self.assertRaises(ValueError):
            MergeConfig(asset_dir="../escape")

    def test_asset_dir_absolute_raises(self) -> None:
        with self.assertRaises(ValueError):
            MergeConfig(asset_dir="/tmp/assets")


class SortConfigValidationTests(unittest.TestCase):
    def test_valid_sort_by_filename(self) -> None:
        cfg = SortConfig(by="filename")
        self.assertEqual(cfg.by, "filename")

    def test_valid_sort_by_custom(self) -> None:
        cfg = SortConfig(by="custom", custom_order=("b.md", "a.md"))
        self.assertEqual(cfg.by, "custom")

    def test_invalid_sort_by_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            SortConfig(by="random")
        self.assertIn("sort.by", str(ctx.exception))


class LoadConfigTests(unittest.TestCase):
    def test_load_valid_yaml(self) -> None:
        yaml_text = """
engine: pymupdf
merge:
  enable: true
  output_filename: out.md
  toc_depth: 2
  asset_handling: copy
  asset_dir: imgs
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write(yaml_text)
            tmp = Path(f.name)
        try:
            cfg = load_config(tmp)
            self.assertEqual(cfg.engine, "pymupdf")
            self.assertTrue(cfg.merge.enable)
            self.assertEqual(cfg.merge.toc_depth, 2)
            self.assertEqual(cfg.merge.asset_dir, "imgs")
        finally:
            tmp.unlink(missing_ok=True)

    def test_load_empty_yaml_returns_defaults(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write("")
            tmp = Path(f.name)
        try:
            cfg = load_config(tmp)
            self.assertEqual(cfg.engine, "pymupdf")
        finally:
            tmp.unlink(missing_ok=True)

    def test_load_invalid_yaml_raises_config_error(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write("engine: [broken yaml")
            tmp = Path(f.name)
        try:
            with self.assertRaises(Pdf2MdConfigError):
                load_config(tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def test_load_invalid_engine_raises_config_error(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write("engine: ghostscript\n")
            tmp = Path(f.name)
        try:
            with self.assertRaises(Pdf2MdConfigError):
                load_config(tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def test_load_missing_file_raises_config_error(self) -> None:
        with self.assertRaises(Pdf2MdConfigError):
            load_config(Path("/nonexistent/config.yaml"))

    def test_load_non_mapping_yaml_raises_config_error(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write("- item1\n- item2\n")
            tmp = Path(f.name)
        try:
            with self.assertRaises(Pdf2MdConfigError):
                load_config(tmp)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
