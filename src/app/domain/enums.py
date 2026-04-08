"""Domain enums for copy job states and messaging."""

from __future__ import annotations

from enum import Enum


class JobStatus(str, Enum):
    IDLE = "Idle"
    VALIDATING = "Validating"
    RUNNING = "Running"
    CANCELLING = "Cancelling"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class MessageLevel(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
