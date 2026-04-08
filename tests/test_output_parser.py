from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.infrastructure.robocopy.output_parser import RobocopyOutputParser


class RobocopyOutputParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = RobocopyOutputParser()

    def test_parses_percent_and_current_item(self) -> None:
        parsed = self.parser.parse("  43%        New File                  12345        backup.iso")

        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.percent, 43)
        self.assertEqual(parsed.current_item, "backup.iso")

    def test_parses_summary_lines(self) -> None:
        parsed = self.parser.parse("   Files :         4         4         0         0         0         0")

        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.summary_key, "Files")
        self.assertTrue(parsed.message.startswith("Files:"))

    def test_ignores_blank_lines(self) -> None:
        self.assertIsNone(self.parser.parse("   "))


if __name__ == "__main__":
    unittest.main()
