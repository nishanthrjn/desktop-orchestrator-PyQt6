"""Use case for validating copy source and destination inputs."""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

from app.domain.models import ValidationFeedback, ValidationResult
from app.domain.ports import FileSystemGateway


class ValidateCopyPathsUseCase:
    """Validate user-entered paths with Windows-focused copy job rules."""

    _INVALID_CHARACTERS = set('<>"|?*')
    _RESERVED_NAMES = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
        "LPT1",
        "LPT2",
        "LPT3",
        "LPT4",
        "LPT5",
        "LPT6",
        "LPT7",
        "LPT8",
        "LPT9",
    }

    def __init__(self, filesystem: FileSystemGateway) -> None:
        self._filesystem = filesystem

    def execute(self, source_text: str, destination_text: str) -> ValidationResult:
        source_feedback, normalized_source = self._validate_source(source_text)
        destination_feedback, normalized_destination, destination_exists = self._validate_destination(destination_text)

        if (
            source_feedback.is_valid
            and destination_feedback.is_valid
            and normalized_source is not None
            and normalized_destination is not None
            and self._paths_overlap(normalized_source, normalized_destination)
        ):
            destination_feedback = ValidationFeedback(
                is_valid=False,
                message="Source and destination cannot overlap or contain one another.",
            )

        can_start = source_feedback.is_valid and destination_feedback.is_valid
        return ValidationResult(
            source=source_feedback,
            destination=destination_feedback,
            can_start=can_start,
            normalized_source=normalized_source if source_feedback.is_valid else None,
            normalized_destination=normalized_destination if destination_feedback.is_valid else None,
            destination_exists=destination_exists,
        )

    def _validate_source(self, raw_text: str) -> tuple[ValidationFeedback, Path | None]:
        candidate = self._normalize_path_text(raw_text)
        if not candidate:
            return ValidationFeedback(False, "Select a source folder."), None

        path_error = self._validate_windows_path(candidate)
        if path_error:
            return ValidationFeedback(False, path_error), None

        try:
            normalized = self._filesystem.resolve(Path(candidate))
        except OSError:
            return ValidationFeedback(False, "The source path could not be resolved."), None

        if not self._filesystem.exists(normalized):
            return ValidationFeedback(False, "The source folder is not available."), None

        if not self._filesystem.is_dir(normalized):
            return ValidationFeedback(False, "The source path must point to a folder."), None

        return ValidationFeedback(True, "Source folder ready."), normalized

    def _validate_destination(self, raw_text: str) -> tuple[ValidationFeedback, Path | None, bool]:
        candidate = self._normalize_path_text(raw_text)
        if not candidate:
            return ValidationFeedback(False, "Select a destination folder."), None, False

        path_error = self._validate_windows_path(candidate)
        if path_error:
            return ValidationFeedback(False, path_error), None, False

        try:
            normalized = self._filesystem.resolve(Path(candidate))
        except OSError:
            return ValidationFeedback(False, "The destination path could not be resolved."), None, False

        if self._filesystem.exists(normalized):
            if not self._filesystem.is_dir(normalized):
                return ValidationFeedback(False, "The destination path must point to a folder."), None, False
            return ValidationFeedback(True, "Destination folder ready."), normalized, True

        existing_ancestor = self._filesystem.nearest_existing_ancestor(normalized)
        if existing_ancestor is None:
            return (
                ValidationFeedback(False, "The destination drive or network share is not available."),
                None,
                False,
            )

        if not self._filesystem.is_dir(existing_ancestor):
            return (
                ValidationFeedback(False, "The destination parent must be a folder."),
                None,
                False,
            )

        return ValidationFeedback(True, "Destination will be created when the copy starts."), normalized, False

    @staticmethod
    def _normalize_path_text(path_text: str) -> str:
        expanded = os.path.expandvars(os.path.expanduser(path_text.strip().strip('"')))
        return expanded

    def _validate_windows_path(self, candidate: str) -> str | None:
        pure = PureWindowsPath(candidate)
        if not pure.is_absolute():
            return "Use an absolute Windows path."

        for part in pure.parts:
            if part in {pure.anchor, pure.drive, pure.root, "\\"}:
                continue

            if part.endswith(" ") or part.endswith("."):
                return "Windows path segments cannot end with a space or dot."

            stem = part.split(".")[0].upper()
            if stem in self._RESERVED_NAMES:
                return f'"{part}" uses a reserved Windows name.'

            if any(character in self._INVALID_CHARACTERS for character in part):
                return f'"{part}" contains characters Windows does not allow.'

        return None

    @staticmethod
    def _paths_overlap(source: Path, destination: Path) -> bool:
        source_value = os.path.normcase(os.path.normpath(str(source)))
        destination_value = os.path.normcase(os.path.normpath(str(destination)))
        try:
            common = os.path.normcase(os.path.commonpath([source_value, destination_value]))
        except ValueError:
            return False
        return common in {source_value, destination_value}
