"""Domain models shared across application, infrastructure, and presentation layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .enums import JobStatus, MessageLevel


@dataclass(frozen=True, slots=True)
class CopyProfile:
    """Robocopy defaults for the desktop copy workflow."""

    include_subdirectories: bool = True
    restartable_mode: bool = True
    multi_thread_count: int = 16
    retry_count: int = 2
    wait_seconds: int = 3
    tee_output: bool = True

    def __post_init__(self) -> None:
        if not 1 <= self.multi_thread_count <= 128:
            raise ValueError("Robocopy multi_thread_count must be between 1 and 128.")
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
class CopyRequest:
    """Immutable copy request configuration."""

    source: Path
    destination: Path
    log_file: Path
    create_destination: bool = False
    profile: CopyProfile = field(default_factory=CopyProfile)


@dataclass(frozen=True, slots=True)
class CopyJob:
    """Job entity used by the current execution pipeline."""

    job_id: str
    requested_at: datetime
    request: CopyRequest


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
class CopyProgressEvent:
    """Progress event emitted while the copy engine is running."""

    status: JobStatus
    level: MessageLevel
    message: str
    raw_line: str | None = None
    percent: int | None = None
    current_item: str | None = None
    log_file: Path | None = None
    job_id: str | None = None


@dataclass(frozen=True, slots=True)
class CopyResult:
    """Final outcome of a copy job."""

    job_id: str
    status: JobStatus
    level: MessageLevel
    summary: str
    log_file: Path
    exit_code: int | None = None
