"""Atomic UTF-8, JSON, JSONL, bytes, and verified-copy helpers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterable
from pathlib import Path


class AtomicFileWriter:
    def write_text(self, destination: Path, text: str) -> Path:
        return self._write(destination, lambda handle: handle.write(text.encode("utf-8")))

    def write_json(self, destination: Path, payload: object) -> Path:
        content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        return self.write_text(destination, content)

    def write_jsonl(self, destination: Path, records: Iterable[object]) -> Path:
        def write_records(handle: object) -> None:
            for record in records:
                handle.write(  # type: ignore[attr-defined]
                    (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
                )

        return self._write(destination, write_records)

    def write_bytes(self, destination: Path, payload: bytes) -> Path:
        return self._write(destination, lambda handle: handle.write(payload))

    def copy_verified(self, source: Path, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(
            prefix=f".{destination.stem}-", suffix=".copy.tmp", dir=destination.parent
        )
        os.close(descriptor)
        temporary = Path(name)
        try:
            shutil.copy2(source, temporary)
            if sha256_file(source) != sha256_file(temporary):
                raise OSError("Copied PDF failed SHA-256 verification.")
            os.replace(temporary, destination)
            return destination
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _write(destination: Path, writer: object) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(
            prefix=f".{destination.stem}-", suffix=".tmp", dir=destination.parent
        )
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                writer(handle)  # type: ignore[operator]
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
            return destination
        finally:
            temporary.unlink(missing_ok=True)


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()
