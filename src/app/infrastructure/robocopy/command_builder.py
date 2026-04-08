"""Build robocopy subprocess commands from domain models."""

from __future__ import annotations

from app.domain.models import CopyJob


class RobocopyCommandBuilder:
    """Translate a copy job into a robocopy command list."""

    def build(self, job: CopyJob) -> list[str]:
        request = job.request
        return [
            "robocopy",
            str(request.source),
            str(request.destination),
            *request.profile.robocopy_flags(),
            f"/LOG:{request.log_file}",
        ]
