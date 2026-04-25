"""Build robocopy subprocess commands from domain models."""

from __future__ import annotations

from pathlib import Path

from app.domain.models import CopyJob, CopyProfile, FolderCopyJob


class RobocopyCommandBuilder:
    """Translate copy jobs into robocopy command lists."""

    def __init__(self, default_profile: CopyProfile | None = None) -> None:
        self._default_profile = default_profile or CopyProfile()

    def build(self, job: CopyJob) -> list[str]:
        request = job.request
        return [
            "robocopy",
            str(request.source),
            str(request.destination),
            *request.profile.robocopy_flags(),
            f"/LOG:{request.log_file}",
        ]

    def build_selected_folder_command(
        self,
        folder_job: FolderCopyJob,
        log_file: Path,
        profile: CopyProfile | None = None,
    ) -> list[str]:
        effective_profile = profile or self._default_profile
        return [
            "robocopy",
            str(folder_job.source_folder),
            str(folder_job.destination_folder),
            *effective_profile.robocopy_flags(),
            f"/LOG+:{log_file}",
        ]
