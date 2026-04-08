"""Backward-compatible import for path validation."""

from __future__ import annotations

from .validate_paths import ValidatePathsUseCase

ValidateCopyPathsUseCase = ValidatePathsUseCase

__all__ = ["ValidatePathsUseCase", "ValidateCopyPathsUseCase"]
