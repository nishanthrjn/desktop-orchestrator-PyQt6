from __future__ import annotations

from contextlib import contextmanager
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.load_source_child_folders import LoadSourceChildFoldersUseCase
from app.domain.errors import ValidationError
from app.infrastructure.filesystem.folder_discovery import FileSystemFolderDiscoveryService
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class FakeDirEntry:
    def __init__(self, name: str, *, is_dir: bool, raise_on_dir_check: bool = False) -> None:
        self.name = name
        self._is_dir = is_dir
        self._raise_on_dir_check = raise_on_dir_check

    def is_dir(self, *, follow_symlinks: bool = False) -> bool:  # noqa: ARG002
        if self._raise_on_dir_check:
            raise OSError("access denied")
        return self._is_dir


@contextmanager
def fake_scandir(entries: list[FakeDirEntry]):
    yield entries


class SourceFolderDiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filesystem = LocalFileSystem()
        self.service = FileSystemFolderDiscoveryService(self.filesystem)
        self.use_case = LoadSourceChildFoldersUseCase(self.filesystem, self.service)

    def test_loads_only_immediate_child_folders_sorted_alphabetically(self) -> None:
        source_root = Path(r"D:\Projects")
        entries = [
            FakeDirEntry("cv-cover-tailor", is_dir=True),
            FakeDirEntry("AutoPlan", is_dir=True),
            FakeDirEntry("notes.txt", is_dir=False),
            FakeDirEntry("blocked", is_dir=True, raise_on_dir_check=True),
        ]

        with (
            patch.object(LocalFileSystem, "exists", return_value=True),
            patch.object(LocalFileSystem, "is_dir", return_value=True),
            patch("app.infrastructure.filesystem.folder_discovery.os.scandir", return_value=fake_scandir(entries)),
        ):
            items = self.use_case.execute(str(source_root))

        self.assertEqual([item.name for item in items], ["AutoPlan", "cv-cover-tailor"])
        self.assertEqual(items[0].relative_path, Path("AutoPlan"))
        self.assertEqual(items[1].absolute_path, source_root / "cv-cover-tailor")

    def test_rejects_missing_source_folder(self) -> None:
        with self.assertRaises(ValidationError):
            self.use_case.execute(r"D:\missing-source-folder")


if __name__ == "__main__":
    unittest.main()
