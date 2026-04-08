"""Use case for cancelling a running copy job."""

from __future__ import annotations

import logging

from app.domain.ports import CopyExecutionEngine


class CancelCopyJobUseCase:
    """Request cancellation of the currently running copy engine operation."""

    def __init__(self, executor: CopyExecutionEngine, logger: logging.Logger) -> None:
        self._executor = executor
        self._logger = logger

    def execute(self) -> bool:
        cancelled = self._executor.cancel()
        if cancelled:
            self._logger.info("Cancellation request forwarded to robocopy executor.")
        else:
            self._logger.info("Cancellation requested but no active robocopy job was running.")
        return cancelled
