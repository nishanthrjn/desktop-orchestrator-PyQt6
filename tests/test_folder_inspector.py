from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.infrastructure.filesystem.folder_inspector import FolderInspector
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class FolderInspectorTests(unittest.TestCase):
    def test_collects_folder_counts_and_size(self) -> None:
        filesystem = LocalFileSystem()
        inspector = FolderInspector(filesystem)
        temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests"
        temp_root.mkdir(exist_ok=True)

        with tempfile.TemporaryDirectory(dir=temp_root) as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            (source / "docs").mkdir(parents=True)
            (source / "images" / "nested").mkdir(parents=True)
            (source / "root.txt").write_text("root", encoding="utf-8")
            (source / "docs" / "readme.md").write_text("documentation", encoding="utf-8")
            (source / "images" / "nested" / "photo.bin").write_bytes(b"\x00" * 12)

            details = inspector.inspect(source)

            self.assertEqual(details.path, filesystem.resolve(source))
            self.assertEqual(details.file_count, 3)
            self.assertEqual(details.folder_count, 3)
            self.assertEqual(details.total_size, 4 + 13 + 12)
            self.assertEqual(details.unreadable_entries, 0)
            self.assertIsNotNone(details.allocation_unit_size)
            self.assertIsNotNone(details.estimated_size_on_disk)
            self.assertGreaterEqual(details.estimated_size_on_disk or 0, details.total_size)


if __name__ == "__main__":
    unittest.main()
