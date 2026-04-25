"""Shared robocopy exit-code classification helpers."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import JobStatus, MessageLevel


@dataclass(frozen=True, slots=True)
class RobocopyExitClassification:
    """Normalized interpretation of a robocopy exit code."""

    status: JobStatus
    level: MessageLevel
    is_failure: bool
    is_warning: bool


def classify_robocopy_exit_code(
    exit_code: int | None,
    *,
    cancelled: bool = False,
) -> RobocopyExitClassification:
    """Treat robocopy exit codes 0-7 as non-fatal and 8+ as failures."""

    if cancelled:
        return RobocopyExitClassification(
            status=JobStatus.CANCELLED,
            level=MessageLevel.WARNING,
            is_failure=False,
            is_warning=True,
        )
    if exit_code is None:
        return RobocopyExitClassification(
            status=JobStatus.FAILED,
            level=MessageLevel.ERROR,
            is_failure=True,
            is_warning=False,
        )
    if exit_code >= 8:
        return RobocopyExitClassification(
            status=JobStatus.FAILED,
            level=MessageLevel.ERROR,
            is_failure=True,
            is_warning=False,
        )
    if exit_code in {0, 1}:
        return RobocopyExitClassification(
            status=JobStatus.COMPLETED,
            level=MessageLevel.SUCCESS,
            is_failure=False,
            is_warning=False,
        )
    return RobocopyExitClassification(
        status=JobStatus.COMPLETED,
        level=MessageLevel.WARNING,
        is_failure=False,
        is_warning=True,
    )
