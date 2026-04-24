from __future__ import annotations

import sys
import unittest
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.validate_delete_target import ValidateDeleteTargetUseCase
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class ValidateDeleteTargetUseCaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filesystem = LocalFileSystem()
        self.temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests-delete"
        self.temp_root.mkdir(exist_ok=True)

    def test_accepts_existing_file_and_folder_targets(self) -> None:
        use_case = ValidateDeleteTargetUseCase(self.filesystem)
        root = self._make_case_dir()
        file_target = root / "old.log"
        file_target.write_text("stale", encoding="utf-8")
        folder_target = root / "cleanup"
        folder_target.mkdir()

        file_result = use_case.execute(str(file_target))
        folder_result = use_case.execute(str(folder_target))

        self.assertTrue(file_result.can_start)
        self.assertTrue(file_result.is_file)
        self.assertEqual(file_result.target.message, "Delete target file ready.")
        self.assertTrue(folder_result.can_start)
        self.assertTrue(folder_result.is_directory)
        self.assertEqual(folder_result.target.message, "Delete target folder ready.")

    def test_rejects_drive_root_and_protected_parent(self) -> None:
        root = self._make_case_dir()
        workspace = root / "workspace"
        workspace.mkdir()
        use_case = ValidateDeleteTargetUseCase(self.filesystem, protected_paths=(workspace,))

        root_result = use_case.execute(root.anchor)
        protected_parent_result = use_case.execute(str(root))

        self.assertFalse(root_result.can_start)
        self.assertEqual(root_result.target.message, "Deleting a drive root or share root is not allowed.")
        self.assertFalse(protected_parent_result.can_start)
        self.assertIn("running application folder", protected_parent_result.target.message)

    def _make_case_dir(self) -> Path:
        case_dir = self.temp_root / uuid4().hex
        case_dir.mkdir()
        self.addCleanup(lambda path=case_dir: rmtree(path, ignore_errors=True))
        return case_dir


if __name__ == "__main__":
    unittest.main()
