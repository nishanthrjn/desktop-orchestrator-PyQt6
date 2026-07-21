"""Domain enums for copy workflows, duplicate scanning, and messaging."""

from __future__ import annotations

from enum import Enum


class JobStatus(str, Enum):
    IDLE = "Idle"
    VALIDATING = "Validating"
    SCANNING = "Scanning"
    SCAN_COMPLETED = "Scan Completed"
    SCAN_FAILED = "Scan Failed"
    RUNNING = "Running"
    DELETING = "Deleting"
    VERIFYING = "Verifying"
    BUILDING_COPY_PLAN = "Building Copy Plan"
    COPYING_SELECTED = "Copying Selected"
    CANCELLING = "Cancelling"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class MessageLevel(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class OperationMode(str, Enum):
    DIRECT_COPY = "Direct Copy"
    DUPLICATE_AWARE = "Duplicate-Aware Copy"


class DirectCopyEngine(str, Enum):
    ROBOCOPY = "Robocopy"
    PARALLEL_FOLDER_COPY = "Parallel Folder Copy"


class DuplicateDetectionMode(str, Enum):
    PATH_AWARE = "Path-aware"
    GLOBAL_CONTENT = "Global content"


class FileClassification(str, Enum):
    NON_DUPLICATE = "Non-Duplicate"
    EXACT_DUPLICATE = "Exact Duplicate"
    CONFLICT = "Conflict"
    UNREADABLE = "Unreadable"
    SKIPPED = "Skipped"


class VerificationLevel(str, Enum):
    NONE = "None"
    PARTIAL_FINGERPRINT = "Partial Fingerprint"
    FULL_HASH = "Full Hash"


class OverwritePolicy(str, Enum):
    SKIP = "Skip Existing"
    OVERWRITE = "Overwrite Existing"
    RENAME = "Rename New Copy"


class CopyPlanAction(str, Enum):
    COPY = "Copy"
    SKIP = "Skip"


class PdfExportOverwritePolicy(str, Enum):
    """Existing-output behavior for PDF page image export."""

    ASK = "Ask before overwriting"
    OVERWRITE = "Overwrite existing files"
    SKIP = "Skip existing files"
    UNIQUE_FOLDER = "Create a new uniquely named output folder"


class PdfPageStatus(str, Enum):
    """Terminal status for one expected PDF page."""

    SUCCESS = "Success"
    SKIPPED = "Skipped"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class StitchingStatus(str, Enum):
    """Terminal outcome of optional per-PDF image stitching."""

    NOT_REQUESTED = "NotRequested"
    SKIPPED_DUE_TO_PAGE_FAILURES = "SkippedDueToPageFailures"
    SKIPPED_EXISTING = "SkippedExisting"
    SUCCESS = "Success"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class PdfFileStatus(str, Enum):
    """Validation and conversion status for one selected PDF."""

    VALIDATING = "Validating"
    READY = "Ready"
    INVALID = "Invalid"
    CONVERTING = "Converting"
    COMPLETED = "Completed"
    COMPLETED_WITH_SKIPPED_PAGES = "Completed with skipped pages"
    COMPLETED_WITH_FAILED_PAGES = "Completed with failed pages"
    CANCELLED = "Cancelled"
    FAILED = "Failed"


class PdfBatchStatus(str, Enum):
    """Terminal status for a PDF export batch."""

    COMPLETED_SUCCESSFULLY = "Completed successfully"
    COMPLETED_WITH_WARNINGS = "Completed with warnings"
    COMPLETED_WITH_FAILED_PAGES = "Completed with failed pages"
    CANCELLED = "Cancelled"
    FAILED_COMPLETELY = "Failed completely"
