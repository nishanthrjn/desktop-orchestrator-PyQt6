from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.start_copy_job import StartCopyJobUseCase
from app.application.use_cases.validate_copy_paths import ValidateCopyPathsUseCase
from app.domain.enums import JobStatus, MessageLevel
from app.domain.models import CopyProgressEvent, CopyResult
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.logging.log_paths import LogPathStrategy


class RecordingEngine:
    def __init__(self) -> None:
        self.last_job = None

    def execute(self, job, on_event):
        self.last_job = job
        on_event(
            CopyProgressEvent(
                status=JobStatus.RUNNING,
                level=MessageLevel.INFO,
                message="Copy started.",
                log_file=job.request.log_file,
                job_id=job.job_id,
            )
        )
        return CopyResult(
            job_id=job.job_id,
            status=JobStatus.COMPLETED,
            level=MessageLevel.SUCCESS,
            summary="Copy completed successfully.",
            log_file=job.request.log_file,
            exit_code=1,
        )

    def cancel(self) -> bool:
        return False

    def is_running(self) -> bool:
        return False


class StartCopyJobUseCaseTests(unittest.TestCase):
    def test_creates_missing_destination_before_execution(self) -> None:
        filesystem = LocalFileSystem()
        validator = ValidateCopyPathsUseCase(filesystem)
        engine = RecordingEngine()

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            source = temp_path / "source"
            source.mkdir()
            destination = temp_path / "nested" / "backup"
            log_paths = LogPathStrategy(temp_path / "logs")

            use_case = StartCopyJobUseCase(
                validator=validator,
                engine=engine,
                filesystem=filesystem,
                log_paths=log_paths,
                logger=logging.getLogger("test.start"),
            )

            events: list[CopyProgressEvent] = []
            result = use_case.execute(
                source_text=str(source),
                destination_text=str(destination),
                create_destination=True,
                profile=None,
                on_event=events.append,
            )

            self.assertTrue(destination.exists())
            self.assertIsNotNone(engine.last_job)
            self.assertEqual(result.status, JobStatus.COMPLETED)
            self.assertGreaterEqual(len(events), 2)


if __name__ == "__main__":
    unittest.main()
