"""Use case for validating a delete target path."""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

from app.domain.models import DeleteValidationResult, ValidationFeedback
from app.domain.ports import FileSystemGateway


class ValidateDeleteTargetUseCase:
    """Validate a file or folder path before starting a delete job."""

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

    def __init__(self, filesystem: FileSystemGateway, *, protected_paths: tuple[Path, ...] = ()) -> None:
        self._filesystem = filesystem
        self._protected_paths = tuple(self._filesystem.resolve(path) for path in protected_paths)

    def execute(self, target_text: str) -> DeleteValidationResult:
        candidate = self._normalize_path_text(target_text)
        if not candidate:
            return DeleteValidationResult(
                target=ValidationFeedback(False, "Select a file or folder to delete."),
                can_start=False,
            )

        path_error = self._validate_windows_path(candidate)
        if path_error:
            return DeleteValidationResult(
                target=ValidationFeedback(False, path_error),
                can_start=False,
            )

        try:
            normalized = self._filesystem.resolve(Path(candidate))
        except OSError:
            return DeleteValidationResult(
                target=ValidationFeedback(False, "The delete target path could not be resolved."),
                can_start=False,
            )

        if not self._filesystem.exists(normalized):
            return DeleteValidationResult(
                target=ValidationFeedback(False, "The selected delete target is not available."),
                can_start=False,
                normalized_target=normalized,
            )

        if self._is_root_path(normalized):
            return DeleteValidationResult(
                target=ValidationFeedback(False, "Deleting a drive root or share root is not allowed."),
                can_start=False,
                normalized_target=normalized,
                target_exists=True,
            )

        if self._targets_protected_path(normalized):
            return DeleteValidationResult(
                target=ValidationFeedback(
                    False,
                    "Deleting the running application folder or one of its parent folders is not allowed.",
                ),
                can_start=False,
                normalized_target=normalized,
                target_exists=True,
            )

        if self._filesystem.is_dir(normalized):
            return DeleteValidationResult(
                target=ValidationFeedback(True, "Delete target folder ready."),
                can_start=True,
                normalized_target=normalized,
                target_exists=True,
                is_directory=True,
            )

        if self._filesystem.is_file(normalized):
            target_size = None
            try:
                target_size = normalized.stat().st_size
            except OSError:
                target_size = None
            return DeleteValidationResult(
                target=ValidationFeedback(True, "Delete target file ready."),
                can_start=True,
                normalized_target=normalized,
                target_exists=True,
                is_file=True,
                target_size=target_size,
            )

        return DeleteValidationResult(
            target=ValidationFeedback(False, "The delete target must be an existing file or folder."),
            can_start=False,
            normalized_target=normalized,
            target_exists=True,
        )

    @staticmethod
    def _normalize_path_text(path_text: str) -> str:
        return os.path.expandvars(os.path.expanduser(path_text.strip().strip('"')))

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
    def _is_root_path(path: Path) -> bool:
        path_value = os.path.normcase(os.path.normpath(str(path)))
        anchor = path.anchor or str(path)
        anchor_value = os.path.normcase(os.path.normpath(anchor))
        return path_value == anchor_value

    def _targets_protected_path(self, target: Path) -> bool:
        target_value = os.path.normcase(os.path.normpath(str(target)))
        for protected in self._protected_paths:
            protected_value = os.path.normcase(os.path.normpath(str(protected)))
            try:
                common = os.path.normcase(os.path.commonpath([target_value, protected_value]))
            except ValueError:
                continue
            if common == target_value:
                return True
        return False
