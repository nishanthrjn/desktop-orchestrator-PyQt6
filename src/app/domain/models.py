"""Domain models shared across application, infrastructure, and presentation layers."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from .enums import (
    CopyPlanAction,
    DirectCopyEngine,
    FileClassification,
    FolderCopyStatus,
    JobStatus,
    MessageLevel,
    OverwritePolicy,
    VerificationLevel,
)


@dataclass(frozen=True, slots=True)
class CopyProfile:
    """Robocopy defaults for the desktop copy workflow."""

    include_subdirectories: bool = True
    restartable_mode: bool = True
    multi_thread_count: int = 16
    retry_count: int = 2
    wait_seconds: int = 3
    tee_output: bool = True
    direct_copy_engine: DirectCopyEngine = DirectCopyEngine.PARALLEL_FOLDER_COPY
    parallel_copy_workers: int = 4

    def __post_init__(self) -> None:
        if not 1 <= self.multi_thread_count <= 128:
            raise ValueError("Robocopy multi_thread_count must be between 1 and 128.")
        if not 1 <= self.parallel_copy_workers <= 32:
            raise ValueError("Parallel copy worker count must be between 1 and 32.")
        if self.retry_count < 0:
            raise ValueError("Robocopy retry_count must be 0 or greater.")
        if self.wait_seconds < 0:
            raise ValueError("Robocopy wait_seconds must be 0 or greater.")

    def robocopy_flags(self) -> tuple[str, ...]:
        flags: list[str] = []
        if self.include_subdirectories:
            flags.append("/E")
        if self.restartable_mode:
            flags.append("/Z")
        flags.extend(
            [
                f"/MT:{self.multi_thread_count}",
                f"/R:{self.retry_count}",
                f"/W:{self.wait_seconds}",
            ]
        )
        if self.tee_output:
            flags.append("/TEE")
        return tuple(flags)


@dataclass(frozen=True, slots=True)
class DeleteProfile:
    """Deletion workflow options for the desktop cleanup tab."""

    parallel_enabled: bool = True
    parallel_workers: int = 4
    delete_root: bool = True

    def __post_init__(self) -> None:
        if not 1 <= self.parallel_workers <= 32:
            raise ValueError("Delete parallel_workers must be between 1 and 32.")


@dataclass(frozen=True, slots=True)
class CopyRequest:
    """Immutable copy request configuration."""

    source: Path
    destination: Path
    log_file: Path
    create_destination: bool = False
    profile: CopyProfile = field(default_factory=CopyProfile)


@dataclass(frozen=True, slots=True)
class CopyJob:
    """Job entity used by the direct copy execution pipeline."""

    job_id: str
    requested_at: datetime
    request: CopyRequest


@dataclass(frozen=True, slots=True)
class DeleteRequest:
    """Immutable delete request configuration."""

    target: Path
    log_file: Path
    profile: DeleteProfile = field(default_factory=DeleteProfile)


@dataclass(frozen=True, slots=True)
class DeleteJob:
    """Job entity used by the delete execution pipeline."""

    job_id: str
    requested_at: datetime
    request: DeleteRequest


@dataclass(frozen=True, slots=True)
class ValidationFeedback:
    """Validation message for a single user input."""

    is_valid: bool
    message: str


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Validation result for both source and destination paths."""

    source: ValidationFeedback
    destination: ValidationFeedback
    can_start: bool
    normalized_source: Path | None = None
    normalized_destination: Path | None = None
    destination_exists: bool = False

    def first_error_message(self) -> str | None:
        if not self.source.is_valid:
            return self.source.message
        if not self.destination.is_valid:
            return self.destination.message
        return None


@dataclass(frozen=True, slots=True)
class DeleteValidationResult:
    """Validation result for the delete target path."""

    target: ValidationFeedback
    can_start: bool
    normalized_target: Path | None = None
    target_exists: bool = False
    is_directory: bool = False
    is_file: bool = False
    target_size: int | None = None

    def first_error_message(self) -> str | None:
        if not self.target.is_valid:
            return self.target.message
        return None


@dataclass(frozen=True, slots=True)
class FolderDetails:
    """Aggregated metadata for an existing folder tree."""

    path: Path
    file_count: int
    folder_count: int
    total_size: int
    unreadable_entries: int = 0
    allocation_unit_size: int | None = None
    estimated_size_on_disk: int | None = None


@dataclass(frozen=True, slots=True)
class SourceFolderItem:
    """Immediate child folder surfaced for selected-folder copy mode."""

    name: str
    absolute_path: Path
    relative_path: Path
    selected: bool = False
    size: int | None = None
    file_count: int | None = None


@dataclass(frozen=True, slots=True)
class FolderCopyJob:
    """Single robocopy folder job inside a selected-folder copy session."""

    source_folder: Path
    destination_folder: Path
    status: FolderCopyStatus = FolderCopyStatus.PENDING
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: str | None = None
    exit_code: int | None = None


@dataclass(frozen=True, slots=True)
class FileEntry:
    """Structured representation of a discovered file."""

    absolute_path: Path
    relative_path: Path
    size: int
    modified_time: datetime | None
    partial_hash: str | None = None
    full_hash: str | None = None

    def with_partial_hash(self, value: str) -> "FileEntry":
        return replace(self, partial_hash=value)

    def with_full_hash(self, value: str) -> "FileEntry":
        return replace(self, full_hash=value)


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    """Classification result for a source file against the destination tree."""

    source_file: FileEntry
    destination_file: FileEntry | None
    classification: FileClassification
    match_reason: str
    verification_level: VerificationLevel = VerificationLevel.NONE

    @property
    def is_selectable(self) -> bool:
        return self.classification == FileClassification.NON_DUPLICATE


@dataclass(frozen=True, slots=True)
class ScanSummary:
    """Aggregate information for a duplicate-aware scan."""

    total_source_files: int
    total_destination_files: int
    non_duplicate_count: int
    duplicate_count: int
    conflict_count: int
    unreadable_count: int
    skipped_count: int
    scanned_bytes: int
    elapsed_time: float


@dataclass(frozen=True, slots=True)
class ScanResult:
    """Structured duplicate scan outcome."""

    items: tuple[DuplicateMatch, ...]
    summary: ScanSummary

    def default_selected_items(self) -> tuple[DuplicateMatch, ...]:
        return tuple(item for item in self.items if item.is_selectable)


@dataclass(frozen=True, slots=True)
class CopySelection:
    """Selection of reviewed scan items for selective copy."""

    selected_items: tuple[DuplicateMatch, ...]
    destination_root: Path
    overwrite_policy: OverwritePolicy


@dataclass(frozen=True, slots=True)
class PlannedCopyItem:
    """Single planned copy decision produced from a review selection."""

    source_file: FileEntry
    destination_path: Path
    action: CopyPlanAction
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class CopyPlan:
    """Concrete copy instructions for the selective copy workflow."""

    planned_items: tuple[PlannedCopyItem, ...]
    bytes_to_copy: int
    folder_creations: tuple[Path, ...]
    overwrite_policy: OverwritePolicy

    @property
    def copyable_items(self) -> tuple[PlannedCopyItem, ...]:
        return tuple(item for item in self.planned_items if item.action == CopyPlanAction.COPY)


@dataclass(frozen=True, slots=True)
class SelectedFolderCopyPlan:
    """Concrete robocopy instructions for copying selected source folders."""

    source_root: Path
    destination_root: Path
    selected_folders: tuple[SourceFolderItem, ...]
    total_folder_count: int
    estimated_file_count: int | None = None
    estimated_bytes: int | None = None
    folder_jobs: tuple[FolderCopyJob, ...] = field(default_factory=tuple)

    @property
    def runnable_jobs(self) -> tuple[FolderCopyJob, ...]:
        return tuple(job for job in self.folder_jobs if job.status == FolderCopyStatus.PENDING)


@dataclass(frozen=True, slots=True)
class ScanProgressEvent:
    """Progress event emitted while duplicate scanning is running."""

    status: JobStatus
    level: MessageLevel
    message: str
    processed_source_files: int = 0
    total_destination_files: int = 0
    scanned_bytes: int = 0
    percent: int | None = None
    current_item: str | None = None
    latest_match: DuplicateMatch | None = None
    log_file: Path | None = None
    job_id: str | None = None


@dataclass(frozen=True, slots=True)
class CopyProgressEvent:
    """Progress event emitted while a copy engine is running."""

    status: JobStatus
    level: MessageLevel
    message: str
    raw_line: str | None = None
    percent: int | None = None
    current_item: str | None = None
    log_file: Path | None = None
    job_id: str | None = None
    processed_items: int | None = None
    total_items: int | None = None
    bytes_processed: int = 0
    bytes_total: int | None = None
    destination_path: Path | None = None
    current_folder: str | None = None
    folder_percent: int | None = None
    file_percent: int | None = None
    processed_folders: int | None = None
    total_folders: int | None = None
    item_bytes_processed: int = 0
    item_bytes_total: int | None = None
    folder_bytes_processed: int = 0
    folder_bytes_total: int | None = None


@dataclass(frozen=True, slots=True)
class DeleteProgressEvent:
    """Progress event emitted while a delete engine is running."""

    status: JobStatus
    level: MessageLevel
    message: str
    raw_line: str | None = None
    percent: int | None = None
    current_item: str | None = None
    log_file: Path | None = None
    job_id: str | None = None
    processed_items: int | None = None
    total_items: int | None = None
    bytes_processed: int = 0
    bytes_total: int | None = None
    current_folder: str | None = None
    folder_percent: int | None = None
    file_percent: int | None = None
    processed_folders: int | None = None
    total_folders: int | None = None
    item_bytes_processed: int = 0
    item_bytes_total: int | None = None
    folder_bytes_processed: int = 0
    folder_bytes_total: int | None = None


@dataclass(frozen=True, slots=True)
class CopyResult:
    """Final outcome of a copy job."""

    job_id: str
    status: JobStatus
    level: MessageLevel
    summary: str
    log_file: Path
    exit_code: int | None = None
    copied_files: int = 0
    skipped_files: int = 0
    failed_files: int = 0
    bytes_copied: int = 0
    completed_folders: int = 0
    failed_folders: int = 0
    cancelled_folders: int = 0
    skipped_folders: int = 0
    total_folders: int = 0


@dataclass(frozen=True, slots=True)
class DeleteResult:
    """Final outcome of a delete job."""

    job_id: str
    status: JobStatus
    level: MessageLevel
    summary: str
    log_file: Path
    deleted_files: int = 0
    deleted_folders: int = 0
    failed_items: int = 0
    bytes_deleted: int = 0
    remaining_items: int = 0
    target_deleted: bool = False
