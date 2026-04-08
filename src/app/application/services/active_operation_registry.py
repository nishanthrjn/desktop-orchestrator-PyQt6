"""Shared operation cancellation and exclusivity helpers."""

from __future__ import annotations

import threading
from collections.abc import Callable
from uuid import uuid4

from app.domain.errors import CopyExecutionError


class CancellationToken:
    """Thread-safe cancellation token for background operations."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> bool:
        already_cancelled = self._event.is_set()
        self._event.set()
        return not already_cancelled

    def is_cancelled(self) -> bool:
        return self._event.is_set()


class ActiveOperationRegistry:
    """Ensure only one long-running operation owns cancellation at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_operation_id: str | None = None
        self._cancel_callback: Callable[[], bool] | None = None

    def activate(self, cancel_callback: Callable[[], bool]) -> str:
        with self._lock:
            if self._cancel_callback is not None:
                raise CopyExecutionError("Another file operation is already running.")
            operation_id = uuid4().hex
            self._active_operation_id = operation_id
            self._cancel_callback = cancel_callback
            return operation_id

    def clear(self, operation_id: str) -> None:
        with self._lock:
            if self._active_operation_id == operation_id:
                self._active_operation_id = None
                self._cancel_callback = None

    def cancel_active(self) -> bool:
        with self._lock:
            cancel_callback = self._cancel_callback
        if cancel_callback is None:
            return False
        return bool(cancel_callback())

    def has_active_operation(self) -> bool:
        with self._lock:
            return self._cancel_callback is not None
