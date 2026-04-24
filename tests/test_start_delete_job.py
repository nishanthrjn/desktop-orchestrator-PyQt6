from __future__ import annotations

import logging
import sys
import unittest
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.start_delete_job import StartDeleteJobUseCase
from app.application.use_cases.validate_delete_target import ValidateDeleteTargetUseCase
from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import DeleteProfile, DeleteProgressEvent, DeleteResult
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.log_paths import LogPathStrategy


class RecordingDeleteEngine:
    def __init__(self) -> None:
        self.last_job = None

    def execute(self, job, on_event):
        self.last_job = job
        on_event(
            DeleteProgressEvent(
                status=JobStatus.DELETING,
                level=MessageLevel.INFO,
                message="Delete started.",
                log_file=job.request.log_file,
                job_id=job.job_id,
            )
        )
        return DeleteResult(
            job_id=job.job_id,
            status=JobStatus.COMPLETED,
            level=MessageLevel.SUCCESS,
            summary="Delete completed successfully.",
            log_file=job.request.log_file,
            deleted_files=1,
            target_deleted=True,
        )

    def cancel(self) -> bool:
        return False

    def is_running(self) -> bool:
        return False


class StartDeleteJobUseCaseTests(unittest.TestCase):
    def test_creates_delete_job_for_valid_target(self) -> None:
        filesystem = LocalFileSystem()
        validator = ValidateDeleteTargetUseCase(filesystem)
        engine = RecordingDeleteEngine()
        temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests-delete"
        temp_root.mkdir(exist_ok=True)

        temp_path = temp_root / uuid4().hex
        temp_path.mkdir()
        self.addCleanup(lambda: rmtree(temp_path, ignore_errors=True))
        target = temp_path / "old.txt"
        target.write_text("old-data", encoding="utf-8")
        log_paths = LogPathStrategy(temp_path / "logs")

        use_case = StartDeleteJobUseCase(
            validator=validator,
            engine=engine,
            log_paths=log_paths,
            logger=logging.getLogger("test.delete-start"),
        )

        events: list[DeleteProgressEvent] = []
        result = use_case.execute(
            target_text=str(target),
            profile=DeleteProfile(parallel_enabled=False, parallel_workers=1, delete_root=True),
            on_event=events.append,
        )

        self.assertIsNotNone(engine.last_job)
        self.assertEqual(engine.last_job.request.target, target)
        self.assertEqual(result.status, JobStatus.COMPLETED)
        self.assertGreaterEqual(len(events), 2)


if __name__ == "__main__":
    unittest.main()
