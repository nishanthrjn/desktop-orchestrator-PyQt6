from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.build_copy_plan import BuildCopyPlanUseCase
from app.domain.enums import FileClassification, OverwritePolicy
from app.domain.errors import ValidationError
from app.domain.models import CopySelection, DuplicateMatch, FileEntry
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class BuildCopyPlanUseCaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filesystem = LocalFileSystem()
        self.use_case = BuildCopyPlanUseCase(self.filesystem)

    def test_renames_destination_when_policy_is_rename(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            destination_root = root / "destination"
            existing = destination_root / "docs" / "report.txt"
            existing.parent.mkdir(parents=True)
            existing.write_text("old", encoding="utf-8")

            selection = CopySelection(
                selected_items=(self._non_duplicate_match(root / "source" / "docs" / "report.txt", Path("docs") / "report.txt", 42),),
                destination_root=destination_root,
                overwrite_policy=OverwritePolicy.RENAME,
            )

            plan = self.use_case.execute(selection)

            self.assertEqual(plan.bytes_to_copy, 42)
            self.assertEqual(plan.planned_items[0].destination_path.name, "report (1).txt")

    def test_skips_existing_destination_when_policy_is_skip(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            destination_root = root / "destination"
            existing = destination_root / "docs" / "report.txt"
            existing.parent.mkdir(parents=True)
            existing.write_text("old", encoding="utf-8")

            selection = CopySelection(
                selected_items=(self._non_duplicate_match(root / "source" / "docs" / "report.txt", Path("docs") / "report.txt", 42),),
                destination_root=destination_root,
                overwrite_policy=OverwritePolicy.SKIP,
            )

            plan = self.use_case.execute(selection)

            self.assertEqual(plan.bytes_to_copy, 0)
            self.assertEqual(plan.planned_items[0].action.value, "Skip")

    def test_rejects_non_non_duplicate_selection(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            match = DuplicateMatch(
                source_file=FileEntry(root / "source" / "conflict.txt", Path("conflict.txt"), 10, datetime.now().astimezone()),
                destination_file=None,
                classification=FileClassification.CONFLICT,
                match_reason="Conflict",
            )
            selection = CopySelection(
                selected_items=(match,),
                destination_root=root / "destination",
                overwrite_policy=OverwritePolicy.SKIP,
            )

            with self.assertRaises(ValidationError):
                self.use_case.execute(selection)

    @staticmethod
    def _non_duplicate_match(source_path: Path, relative_path: Path, size: int) -> DuplicateMatch:
        return DuplicateMatch(
            source_file=FileEntry(source_path, relative_path, size, datetime.now().astimezone()),
            destination_file=None,
            classification=FileClassification.NON_DUPLICATE,
            match_reason="Ready to copy.",
        )


if __name__ == "__main__":
    unittest.main()
