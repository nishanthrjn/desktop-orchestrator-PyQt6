from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.infrastructure.pdf2md.discovery import discover_markdowns, discover_pdfs


class DiscoverPdfsTests(unittest.TestCase):
    def test_single_pdf_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "doc.pdf"
            pdf.write_bytes(b"%PDF-1.4")
            result = discover_pdfs(pdf)
            self.assertEqual(result, [pdf])

    def test_non_pdf_file_returns_empty(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            txt = Path(d) / "readme.txt"
            txt.write_text("text")
            result = discover_pdfs(txt)
            self.assertEqual(result, [])

    def test_directory_recursive(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.pdf").write_bytes(b"%PDF")
            sub = root / "sub"
            sub.mkdir()
            (sub / "b.pdf").write_bytes(b"%PDF")
            result = discover_pdfs(root, recursive=True)
            names = sorted(p.name for p in result)
            self.assertEqual(names, ["a.pdf", "b.pdf"])

    def test_directory_non_recursive(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.pdf").write_bytes(b"%PDF")
            sub = root / "sub"
            sub.mkdir()
            (sub / "b.pdf").write_bytes(b"%PDF")
            result = discover_pdfs(root, recursive=False)
            self.assertEqual([p.name for p in result], ["a.pdf"])

    def test_nonexistent_path_returns_empty(self) -> None:
        result = discover_pdfs(Path("/no/such/path"))
        self.assertEqual(result, [])


class DiscoverMarkdownsTests(unittest.TestCase):
    def test_finds_md_files(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.md").write_text("# A", encoding="utf-8")
            (root / "b.md").write_text("# B", encoding="utf-8")
            result = discover_markdowns(root)
            self.assertEqual(sorted(p.name for p in result), ["a.md", "b.md"])

    def test_excludes_output_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.md").write_text("# A", encoding="utf-8")
            out = root / "combined.md"
            out.write_text("# combined", encoding="utf-8")
            result = discover_markdowns(root, output_file=out)
            self.assertNotIn(out, result)
            self.assertEqual(len(result), 1)

    def test_excludes_empty_files(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "empty.md").write_text("", encoding="utf-8")
            (root / "real.md").write_text("# R", encoding="utf-8")
            result = discover_markdowns(root)
            names = [p.name for p in result]
            self.assertNotIn("empty.md", names)
            self.assertIn("real.md", names)

    def test_ignores_txt_files(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "notes.txt").write_text("text", encoding="utf-8")
            result = discover_markdowns(root)
            self.assertEqual(result, [])

    def test_sorted_by_name(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "c.md").write_text("c", encoding="utf-8")
            (root / "a.md").write_text("a", encoding="utf-8")
            (root / "b.md").write_text("b", encoding="utf-8")
            result = discover_markdowns(root)
            self.assertEqual([p.name for p in result], ["a.md", "b.md", "c.md"])

    def test_nonexistent_directory_returns_empty(self) -> None:
        result = discover_markdowns(Path("/no/such/directory"))
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
