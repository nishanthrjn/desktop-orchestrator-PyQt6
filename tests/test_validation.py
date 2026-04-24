from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.validate_copy_paths import ValidateCopyPathsUseCase
from app.domain.enums import DirectCopyEngine
from app.domain.models import CopyProfile
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class ValidateCopyPathsUseCaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filesystem = LocalFileSystem()
        self.use_case = ValidateCopyPathsUseCase(self.filesystem)

    def test_accepts_existing_source_and_new_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            source.mkdir()
            destination = root / "exports" / "drive-copy"

            result = self.use_case.execute(str(source), str(destination))

            self.assertTrue(result.can_start)
            self.assertFalse(result.destination_exists)
            self.assertEqual(result.destination.message, "Destination will be created when the copy starts.")

    def test_rejects_missing_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "missing"
            destination = root / "target"

            result = self.use_case.execute(str(source), str(destination))

            self.assertFalse(result.can_start)
            self.assertEqual(result.source.message, "The source folder is not available.")

    def test_rejects_overlapping_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            source.mkdir()
            destination = source / "nested"

            result = self.use_case.execute(str(source), str(destination))

            self.assertFalse(result.can_start)
            self.assertEqual(
                result.destination.message,
                "Source and destination cannot overlap or contain one another.",
            )

    def test_copy_profile_defaults_remain_safe(self) -> None:
        profile = CopyProfile()

        self.assertEqual(profile.multi_thread_count, 16)
        self.assertEqual(profile.retry_count, 2)
        self.assertEqual(profile.wait_seconds, 3)
        self.assertTrue(profile.tee_output)
        self.assertEqual(profile.parallel_copy_workers, 4)
        self.assertEqual(profile.direct_copy_engine, DirectCopyEngine.PARALLEL_FOLDER_COPY)


if __name__ == "__main__":
    unittest.main()
