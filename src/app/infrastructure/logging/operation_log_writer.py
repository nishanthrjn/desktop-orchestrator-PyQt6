"""Plain-text per-job log writer for scan and selective-copy workflows."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.infrastructure.filesystem.local_filesystem import LocalFileSystem


class OperationLogWriter:
    """Append timestamped lines to a per-operation log file."""

    def __init__(self, filesystem: LocalFileSystem) -> None:
        self._filesystem = filesystem

    def write_line(self, log_file: Path, message: str) -> None:
        self._filesystem.mkdir(log_file.parent)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._filesystem.open_text(log_file, mode="a", encoding="utf-8") as handle:
            handle.write(f"{timestamp} | {message}\n")
