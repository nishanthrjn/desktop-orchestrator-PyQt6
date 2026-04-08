from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.hashing.content_hasher import ContentHasher


class ContentHasherTests(unittest.TestCase):
    def test_partial_hash_can_match_while_full_hash_differs(self) -> None:
        filesystem = LocalFileSystem()
        hasher = ContentHasher(filesystem, partial_chunk_size=8, full_chunk_size=4)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            file_a = root / "file-a.bin"
            file_b = root / "file-b.bin"
            file_a.write_bytes(b"ABCDEFGH" + b"middle-a" + b"12345678")
            file_b.write_bytes(b"ABCDEFGH" + b"middle-b" + b"12345678")

            self.assertEqual(hasher.partial_hash(file_a, file_a.stat().st_size), hasher.partial_hash(file_b, file_b.stat().st_size))
            self.assertNotEqual(hasher.full_hash(file_a), hasher.full_hash(file_b))


if __name__ == "__main__":
    unittest.main()
