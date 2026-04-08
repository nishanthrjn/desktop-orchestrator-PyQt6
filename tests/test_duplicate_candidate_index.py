from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.infrastructure.duplicates.candidate_index import DuplicateCandidateIndex
from app.domain.models import FileEntry


class DuplicateCandidateIndexTests(unittest.TestCase):
    def test_indexes_by_size_and_relative_path(self) -> None:
        first = FileEntry(
            absolute_path=Path(r"D:\Source\alpha.txt"),
            relative_path=Path("docs/alpha.txt"),
            size=128,
            modified_time=datetime.now().astimezone(),
        )
        second = FileEntry(
            absolute_path=Path(r"D:\Source\beta.txt"),
            relative_path=Path("docs/beta.txt"),
            size=128,
            modified_time=datetime.now().astimezone(),
        )

        index = DuplicateCandidateIndex()
        index.add(first)
        index.add(second)

        self.assertEqual(index.total_files, 2)
        self.assertEqual(index.by_relative_path(Path("docs/alpha.txt")), first)
        self.assertEqual(index.by_size(128), (first, second))


if __name__ == "__main__":
    unittest.main()
