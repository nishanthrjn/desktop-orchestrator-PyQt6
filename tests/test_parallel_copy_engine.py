from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import DirectCopyEngine, JobStatus
from app.domain.models import CopyJob, CopyProfile, CopyRequest
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.filesystem.parallel_copy_engine import ParallelFolderCopyEngine
from app.infrastructure.logging.operation_log_writer import OperationLogWriter


class ParallelFolderCopyEngineTests(unittest.TestCase):
    def test_copies_files_and_emits_structured_progress(self) -> None:
        filesystem = LocalFileSystem()
        engine = ParallelFolderCopyEngine(
            filesystem=filesystem,
            log_writer=OperationLogWriter(filesystem),
            logger=logging.getLogger("test.parallel-copy"),
            buffer_size=4,
        )
        temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests"
        temp_root.mkdir(exist_ok=True)

        with tempfile.TemporaryDirectory(dir=temp_root) as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            destination = root / "destination"
            (source / "alpha").mkdir(parents=True)
            (source / "beta").mkdir(parents=True)
            (source / "root.txt").write_text("root-data", encoding="utf-8")
            (source / "alpha" / "a.txt").write_text("A" * 32, encoding="utf-8")
            (source / "alpha" / "b.txt").write_text("B" * 24, encoding="utf-8")
            (source / "beta" / "c.txt").write_text("C" * 16, encoding="utf-8")

            job = CopyJob(
                job_id="copy1234",
                requested_at=datetime.now().astimezone(),
                request=CopyRequest(
                    source=source,
                    destination=destination,
                    log_file=root / "copy.log",
                    profile=CopyProfile(
                        direct_copy_engine=DirectCopyEngine.PARALLEL_FOLDER_COPY,
                        parallel_copy_workers=2,
                    ),
                ),
            )

            events = []
            result = engine.execute(job, events.append)

            self.assertEqual(result.status, JobStatus.COMPLETED)
            self.assertEqual(result.copied_files, 4)
            self.assertTrue((destination / "root.txt").exists())
            self.assertTrue((destination / "alpha" / "a.txt").exists())
            self.assertTrue((destination / "alpha" / "b.txt").exists())
            self.assertTrue((destination / "beta" / "c.txt").exists())
            self.assertTrue(any(event.current_folder for event in events if getattr(event, "current_folder", None)))
            self.assertTrue(any(event.file_percent is not None for event in events if hasattr(event, "file_percent")))
            self.assertTrue(any(event.total_folders for event in events if hasattr(event, "total_folders")))


if __name__ == "__main__":
    unittest.main()
