"""Chunked content hashing utilities for duplicate detection."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class ContentHasher:
    """Compute staged file fingerprints with chunked reads."""

    DEFAULT_PARTIAL_CHUNK_SIZE = 64 * 1024
    DEFAULT_FULL_CHUNK_SIZE = 1024 * 1024

    def __init__(
        self,
        filesystem: LocalFileSystem,
        partial_chunk_size: int = DEFAULT_PARTIAL_CHUNK_SIZE,
        full_chunk_size: int = DEFAULT_FULL_CHUNK_SIZE,
    ) -> None:
        self._filesystem = filesystem
        self._partial_chunk_size = partial_chunk_size
        self._full_chunk_size = full_chunk_size

    def partial_hash(self, path: Path, size: int | None = None) -> str:
        file_size = size if size is not None else self._filesystem.stat(path).st_size
        digest = hashlib.blake2b(digest_size=32)
        digest.update(file_size.to_bytes(16, "little", signed=False))

        with self._filesystem.open_binary(path, "rb") as handle:
            first_chunk = handle.read(self._partial_chunk_size)
            digest.update(first_chunk)

            if file_size > self._partial_chunk_size:
                tail_size = min(self._partial_chunk_size, file_size)
                handle.seek(max(0, file_size - tail_size))
                last_chunk = handle.read(tail_size)
                digest.update(last_chunk)

        return digest.hexdigest()

    def full_hash(self, path: Path) -> str:
        digest = hashlib.blake2b(digest_size=32)
        with self._filesystem.open_binary(path, "rb") as handle:
            while True:
                chunk = handle.read(self._full_chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()
