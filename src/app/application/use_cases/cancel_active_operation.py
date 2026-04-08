"""Use case for cancelling the currently active long-running operation."""

from __future__ import annotations

import logging

from app.application.services.active_operation_registry import ActiveOperationRegistry


class CancelActiveOperationUseCase:
    """Request cancellation of whichever operation currently owns the worker slot."""

    def __init__(self, active_operations: ActiveOperationRegistry, logger: logging.Logger) -> None:
        self._active_operations = active_operations
        self._logger = logger

    def execute(self) -> bool:
        cancelled = self._active_operations.cancel_active()
        if cancelled:
            self._logger.info("Cancellation request forwarded to the active file operation.")
        else:
            self._logger.info("Cancellation requested but no active file operation was running.")
        return cancelled
