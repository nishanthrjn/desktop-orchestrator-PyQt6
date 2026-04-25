"""Domain enums for copy workflows, duplicate scanning, and messaging."""

from __future__ import annotations

from enum import Enum


class JobStatus(str, Enum):
    IDLE = "Idle"
    SOURCE_SELECTED = "Source Selected"
    VALIDATING = "Validating"
    LOADING_FOLDERS = "Loading Folders"
    FOLDERS_LOADED = "Folders Loaded"
    SCANNING = "Scanning"
    SCAN_COMPLETED = "Scan Completed"
    SCAN_FAILED = "Scan Failed"
    RUNNING = "Running"
    DELETING = "Deleting"
    VERIFYING = "Verifying"
    BUILDING_COPY_PLAN = "Building Copy Plan"
    COPYING_SELECTED = "Copying Selected"
    COPYING_SELECTED_FOLDERS = "Copying Selected Folders"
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
    SELECTED_FOLDERS = "Selected Folders"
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


class FolderCopyStatus(str, Enum):
    PENDING = "Pending"
    RUNNING = "Running"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"
    SKIPPED = "Skipped"
