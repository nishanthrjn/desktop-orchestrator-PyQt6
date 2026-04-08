"""Log file path strategy for application and job logs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path


class LogPathStrategy:
    """Build and manage log file locations for the application."""

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = base_dir

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    def app_dir(self) -> Path:
        return self._base_dir / "app"

    @property
    def job_dir(self) -> Path:
        return self._base_dir / "jobs"

    def ensure_directories(self) -> None:
        self.app_dir.mkdir(parents=True, exist_ok=True)
        self.job_dir.mkdir(parents=True, exist_ok=True)

    def app_log_file(self, now: datetime | None = None) -> Path:
        timestamp = (now or datetime.now()).strftime("%Y-%m-%d")
        self.app_dir.mkdir(parents=True, exist_ok=True)
        return self.app_dir / f"app-{timestamp}.log"

    def create_job_log_path(self, prefix: str, job_id: str) -> Path:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.job_dir.mkdir(parents=True, exist_ok=True)
        return self.job_dir / f"{prefix}-{timestamp}-{job_id}.log"
