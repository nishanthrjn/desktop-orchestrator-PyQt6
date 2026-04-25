from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.build_selected_folder_copy_plan import BuildSelectedFolderCopyPlanUseCase
from app.domain.enums import FolderCopyStatus
from app.domain.errors import ValidationError
from app.domain.models import SourceFolderItem


class FakeFileSystem:
    def __init__(self, *, directories: set[Path] | None = None, files: set[Path] | None = None) -> None:
        self._directories = {path for path in directories or set()}
        self._files = {path for path in files or set()}

    def resolve(self, path: Path) -> Path:
        return Path(path)

    def exists(self, path: Path) -> bool:
        return path in self._directories or path in self._files

    def is_dir(self, path: Path) -> bool:
        return path in self._directories

    def is_file(self, path: Path) -> bool:
        return path in self._files


class BuildSelectedFolderCopyPlanUseCaseTests(unittest.TestCase):
    def test_builds_destination_paths_under_destination_root(self) -> None:
        source_root = Path(r"D:\Projects")
        destination_root = Path(r"E:\Backup")
        source_folder = source_root / "PlanAI"
        filesystem = FakeFileSystem(directories={source_root, destination_root, source_folder})
        use_case = BuildSelectedFolderCopyPlanUseCase(filesystem)

        plan = use_case.execute(
            source_root=source_root,
            destination_root=destination_root,
            selected_folders=(
                SourceFolderItem(
                    name="PlanAI",
                    absolute_path=source_folder,
                    relative_path=Path("PlanAI"),
                    selected=True,
                ),
            ),
        )

        self.assertEqual(plan.total_folder_count, 1)
        self.assertEqual(plan.folder_jobs[0].destination_folder, destination_root / "PlanAI")
        self.assertEqual(plan.folder_jobs[0].status, FolderCopyStatus.PENDING)

    def test_rejects_empty_selection(self) -> None:
        source_root = Path(r"D:\Projects")
        destination_root = Path(r"E:\Backup")
        filesystem = FakeFileSystem(directories={source_root, destination_root})
        use_case = BuildSelectedFolderCopyPlanUseCase(filesystem)

        with self.assertRaises(ValidationError):
            use_case.execute(source_root=source_root, destination_root=destination_root, selected_folders=())

    def test_marks_destination_file_collision_as_skipped(self) -> None:
        source_root = Path(r"D:\Projects")
        destination_root = Path(r"E:\Backup")
        source_folder = source_root / "PlanAI"
        destination_file = destination_root / "PlanAI"
        filesystem = FakeFileSystem(
            directories={source_root, destination_root, source_folder},
            files={destination_file},
        )
        use_case = BuildSelectedFolderCopyPlanUseCase(filesystem)

        plan = use_case.execute(
            source_root=source_root,
            destination_root=destination_root,
            selected_folders=(
                SourceFolderItem(
                    name="PlanAI",
                    absolute_path=source_folder,
                    relative_path=Path("PlanAI"),
                    selected=True,
                ),
            ),
        )

        self.assertEqual(plan.folder_jobs[0].status, FolderCopyStatus.SKIPPED)
        self.assertIn("file", plan.folder_jobs[0].error or "")


if __name__ == "__main__":
    unittest.main()
