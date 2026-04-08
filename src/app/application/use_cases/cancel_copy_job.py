"""Backward-compatible import for active-operation cancellation."""

from __future__ import annotations

from .cancel_active_operation import CancelActiveOperationUseCase

CancelCopyJobUseCase = CancelActiveOperationUseCase

__all__ = ["CancelActiveOperationUseCase", "CancelCopyJobUseCase"]
