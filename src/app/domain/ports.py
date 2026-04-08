"""Ports used by the application and infrastructure layers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from .models import CopyJob, CopyProgressEvent, CopyResult

EventCallback = Callable[[CopyProgressEvent], None]


class FileSystemGateway(Protocol):
    """Filesystem operations required by the application layer."""

    def exists(self, path: Path) -> bool:
        """Return True when the path exists."""

    def is_dir(self, path: Path) -> bool:
        """Return True when the path exists and is a directory."""

    def mkdir(self, path: Path) -> None:
        """Create a directory and any missing parents."""

    def resolve(self, path: Path) -> Path:
        """Resolve or normalize a path."""

    def nearest_existing_ancestor(self, path: Path) -> Path | None:
        """Return the closest existing parent path, if any."""


class CopyExecutionEngine(Protocol):
    """Execution engine contract used by copy job use cases."""

    def execute(self, job: CopyJob, on_event: EventCallback) -> CopyResult:
        """Run the copy job and emit progress events."""

    def cancel(self) -> bool:
        """Request cancellation of the active execution."""

    def is_running(self) -> bool:
        """Return True if the engine is executing a job."""
