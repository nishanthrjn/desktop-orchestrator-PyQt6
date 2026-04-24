from __future__ import annotations

import unittest
import sys
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class LocalFileSystemWindowsApiPathTests(unittest.TestCase):
    def test_long_drive_path_uses_valid_windows_extended_prefix(self) -> None:
        path = PureWindowsPath("E:/LenovoThinkPad/Projects/SourceCodes")
        for index in range(35):
            path /= f"nested-folder-{index:02d}"

        with patch("app.infrastructure.filesystem.local_filesystem.os.name", "nt"):
            value = LocalFileSystem.windows_api_path(path)

        self.assertGreaterEqual(len(str(path)), 248)
        self.assertTrue(value.startswith("\\\\?\\E:\\"), value)
        self.assertFalse(value.startswith("\\?\\E:\\"), value)

    def test_existing_windows_extended_path_is_preserved(self) -> None:
        path = PureWindowsPath("\\\\?\\E:\\LenovoThinkPad\\Projects\\SourceCodes")

        with patch("app.infrastructure.filesystem.local_filesystem.os.name", "nt"):
            value = LocalFileSystem.windows_api_path(path)

        self.assertEqual(value, "\\\\?\\E:\\LenovoThinkPad\\Projects\\SourceCodes")

    def test_unc_path_uses_valid_windows_extended_unc_prefix(self) -> None:
        path = PureWindowsPath("\\\\server\\share\\Projects\\SourceCodes")

        with patch("app.infrastructure.filesystem.local_filesystem.os.name", "nt"):
            value = LocalFileSystem.windows_api_path(path)

        self.assertEqual(value, "\\\\?\\UNC\\server\\share\\Projects\\SourceCodes")


if __name__ == "__main__":
    unittest.main()
