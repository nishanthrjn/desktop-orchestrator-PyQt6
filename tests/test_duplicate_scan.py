from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import DuplicateDetectionMode, FileClassification
from app.infrastructure.duplicates.scanner import DuplicateScanner
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.hashing.content_hasher import ContentHasher
from app.infrastructure.logging.operation_log_writer import OperationLogWriter


class RaisingHasher(ContentHasher):
    def partial_hash(self, path: Path, size: int | None = None) -> str:
        if path.name == "locked.bin":
            raise OSError("simulated hash failure")
        return super().partial_hash(path, size=size)


class DuplicateScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filesystem = LocalFileSystem()

    def test_path_aware_detects_conflict_at_same_relative_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            destination = root / "destination"
            (source / "docs").mkdir(parents=True)
            (destination / "docs").mkdir(parents=True)
            (source / "docs" / "report.txt").write_text("new version", encoding="utf-8")
            (destination / "docs" / "report.txt").write_text("old version", encoding="utf-8")

            scanner = DuplicateScanner(self.filesystem, ContentHasher(self.filesystem), OperationLogWriter(self.filesystem))
            result = scanner.scan(
                job_id="scan001",
                source_root=source,
                destination_root=destination,
                detection_mode=DuplicateDetectionMode.PATH_AWARE,
                log_file=root / "scan.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )

            self.assertEqual(result.summary.conflict_count, 1)
            self.assertEqual(result.items[0].classification, FileClassification.CONFLICT)

    def test_global_content_finds_duplicate_elsewhere(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            destination = root / "destination"
            (source / "docs").mkdir(parents=True)
            (destination / "archive").mkdir(parents=True)
            payload = b"same-content-across-trees"
            (source / "docs" / "report.txt").write_bytes(payload)
            (destination / "archive" / "backup.txt").write_bytes(payload)

            scanner = DuplicateScanner(self.filesystem, ContentHasher(self.filesystem), OperationLogWriter(self.filesystem))
            result = scanner.scan(
                job_id="scan002",
                source_root=source,
                destination_root=destination,
                detection_mode=DuplicateDetectionMode.GLOBAL_CONTENT,
                log_file=root / "scan.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )

            self.assertEqual(result.summary.duplicate_count, 1)
            self.assertEqual(result.items[0].classification, FileClassification.EXACT_DUPLICATE)
            assert result.items[0].destination_file is not None
            self.assertEqual(result.items[0].destination_file.relative_path, Path("archive") / "backup.txt")

    def test_marks_source_as_unreadable_when_hashing_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            destination = root / "destination"
            source.mkdir()
            destination.mkdir()
            payload = b"content"
            (source / "locked.bin").write_bytes(payload)
            (destination / "candidate.bin").write_bytes(payload)

            scanner = DuplicateScanner(self.filesystem, RaisingHasher(self.filesystem), OperationLogWriter(self.filesystem))
            result = scanner.scan(
                job_id="scan003",
                source_root=source,
                destination_root=destination,
                detection_mode=DuplicateDetectionMode.GLOBAL_CONTENT,
                log_file=root / "scan.log",
                on_event=lambda event: None,
                is_cancelled=lambda: False,
            )

            self.assertEqual(result.summary.unreadable_count, 1)
            self.assertEqual(result.items[0].classification, FileClassification.UNREADABLE)


if __name__ == "__main__":
    unittest.main()
