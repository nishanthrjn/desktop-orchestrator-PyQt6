"""Ports used by the application and infrastructure layers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from .enums import DuplicateDetectionMode
from .models import (
    CopyJob,
    CopyPlan,
    CopyProgressEvent,
    CopyResult,
    DeleteJob,
    DeleteProgressEvent,
    DeleteResult,
    FolderDetails,
    ScanProgressEvent,
    ScanResult,
    SelectedFolderCopyPlan,
    SourceFolderItem,
)

EventCallback = Callable[[CopyProgressEvent], None]
DeleteEventCallback = Callable[[DeleteProgressEvent], None]
ScanEventCallback = Callable[[ScanProgressEvent], None]
CancellationCheck = Callable[[], bool]


class FileSystemGateway(Protocol):
    """Filesystem operations required by the application layer."""

    def exists(self, path: Path) -> bool:
        """Return True when the path exists."""

    def is_dir(self, path: Path) -> bool:
        """Return True when the path exists and is a directory."""

    def is_file(self, path: Path) -> bool:
        """Return True when the path exists and is a file."""

    def mkdir(self, path: Path) -> None:
        """Create a directory and any missing parents."""

    def resolve(self, path: Path) -> Path:
        """Resolve or normalize a path."""

    def nearest_existing_ancestor(self, path: Path) -> Path | None:
        """Return the closest existing parent path, if any."""

    def allocation_unit_size(self, path: Path) -> int | None:
        """Return the filesystem allocation unit size for the path volume, if available."""


class CopyExecutionEngine(Protocol):
    """Execution engine contract used by direct copy job use cases."""

    def execute(self, job: CopyJob, on_event: EventCallback) -> CopyResult:
        """Run the copy job and emit progress events."""

    def cancel(self) -> bool:
        """Request cancellation of the active execution."""

    def is_running(self) -> bool:
        """Return True if the engine is executing a job."""


class FolderInspectionService(Protocol):
    """Infrastructure contract for collecting folder metadata."""

    def inspect(self, root: Path, is_cancelled: CancellationCheck | None = None) -> FolderDetails:
        """Return aggregate details for an existing folder tree."""


class SourceFolderDiscoveryService(Protocol):
    """Infrastructure contract for enumerating immediate child folders."""

    def load_child_folders(
        self,
        root: Path,
        is_cancelled: CancellationCheck | None = None,
    ) -> tuple[SourceFolderItem, ...]:
        """Return the immediate child folders for the selected source root."""


class DeleteExecutionEngine(Protocol):
    """Execution engine contract used by delete job use cases."""

    def execute(self, job: DeleteJob, on_event: DeleteEventCallback) -> DeleteResult:
        """Run the delete job and emit progress events."""

    def cancel(self) -> bool:
        """Request cancellation of the active execution."""

    def is_running(self) -> bool:
        """Return True if the engine is executing a job."""


class DuplicateScanService(Protocol):
    """Infrastructure contract for staged duplicate detection."""

    def scan(
        self,
        job_id: str,
        source_root: Path,
        destination_root: Path,
        detection_mode: DuplicateDetectionMode,
        log_file: Path,
        on_event: ScanEventCallback,
        is_cancelled: CancellationCheck,
    ) -> ScanResult:
        """Scan source files against the destination tree and classify each source file."""


class SelectiveCopyExecutor(Protocol):
    """Infrastructure contract for reviewed per-file copy execution."""

    def execute(
        self,
        job_id: str,
        plan: CopyPlan,
        log_file: Path,
        on_event: EventCallback,
        is_cancelled: CancellationCheck,
    ) -> CopyResult:
        """Copy planned files while streaming progress events."""


class SelectedFolderCopyExecutor(Protocol):
    """Infrastructure contract for robocopy-based selected-folder sessions."""

    def execute(
        self,
        job_id: str,
        plan: SelectedFolderCopyPlan,
        log_file: Path,
        on_event: EventCallback,
        is_cancelled: CancellationCheck,
    ) -> CopyResult:
        """Copy the selected source folders while streaming progress events."""
