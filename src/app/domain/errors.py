"""Domain-specific error types."""

from __future__ import annotations


class DomainError(Exception):
    """Base exception for domain and application failures."""


class ValidationError(DomainError):
    """Raised when the requested copy operation is not valid."""


class CopyExecutionError(DomainError):
    """Raised when the copy engine cannot start or complete successfully."""


class DuplicateScanError(DomainError):
    """Raised when duplicate scanning cannot complete successfully."""


class OperationCancelledError(DomainError):
    """Raised when a background operation is cancelled by the user."""


class OperationBusyError(DomainError):
    """Raised when another exclusive long-running operation is active."""


class PdfExportError(DomainError):
    """Raised when a PDF page image export cannot proceed safely."""


class PdfValidationError(PdfExportError):
    """Raised when a selected file is not a supported, readable PDF."""
