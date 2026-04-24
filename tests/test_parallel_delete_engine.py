from __future__ import annotations

import logging
import stat as stat_module
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import JobStatus
from app.domain.models import DeleteJob, DeleteProfile, DeleteRequest
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.filesystem.parallel_delete_engine import ParallelDeleteEngine
from app.infrastructure.logging.operation_log_writer import OperationLogWriter


class ParallelDeleteEngineTests(unittest.TestCase):
    def test_deletes_nested_folder_tree_and_emits_progress(self) -> None:
        filesystem = LocalFileSystem()
        engine = ParallelDeleteEngine(
            filesystem=filesystem,
            log_writer=OperationLogWriter(filesystem),
            logger=logging.getLogger("test.parallel-delete"),
        )
        temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests-delete"
        temp_root.mkdir(exist_ok=True)

        root = temp_root / uuid4().hex
        root.mkdir()
        self.addCleanup(lambda: rmtree(root, ignore_errors=True))
        target = root / "target"
        (target / "alpha" / "beta").mkdir(parents=True)
        (target / "gamma").mkdir(parents=True)
        (target / "alpha" / "beta" / "a.txt").write_text("A" * 32, encoding="utf-8")
        readonly_file = target / "alpha" / "readonly.txt"
        readonly_file.write_text("R" * 16, encoding="utf-8")
        (target / "gamma" / "g.txt").write_text("G" * 12, encoding="utf-8")
        os_log = target / "root.log"
        os_log.write_text("root", encoding="utf-8")
        readonly_file.chmod(stat_module.S_IREAD)

        job = DeleteJob(
            job_id="delete123",
            requested_at=datetime.now().astimezone(),
            request=DeleteRequest(
                target=target,
                log_file=root / "delete.log",
                profile=DeleteProfile(parallel_enabled=True, parallel_workers=2, delete_root=True),
            ),
        )

        events = []
        result = engine.execute(job, events.append)

        self.assertEqual(result.status, JobStatus.COMPLETED)
        self.assertFalse(target.exists())
        self.assertGreaterEqual(result.deleted_files, 4)
        self.assertTrue(any(event.status == JobStatus.VERIFYING for event in events))
        self.assertTrue(any(event.current_item for event in events if getattr(event, "current_item", None)))

    def test_completes_when_target_is_emptied_externally_during_delete(self) -> None:
        class ExternallyEmptiedDeleteEngine(ParallelDeleteEngine):
            PROGRESS_INTERVAL_SECONDS = 0.01
            EXTERNAL_COMPLETION_CHECK_SECONDS = 0.01

            def __init__(self, *args, target: Path, **kwargs) -> None:
                super().__init__(*args, **kwargs)
                self._target = target
                self._emptied = False

            def _remove_file(self, path: Path) -> bool:
                if not self._emptied:
                    self._emptied = True
                    for child in list(self._target.iterdir()):
                        if child.is_dir():
                            rmtree(child, ignore_errors=True)
                        else:
                            child.unlink(missing_ok=True)
                    time.sleep(0.05)
                return super()._remove_file(path)

        filesystem = LocalFileSystem()
        temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests-delete"
        temp_root.mkdir(exist_ok=True)

        root = temp_root / uuid4().hex
        root.mkdir()
        self.addCleanup(lambda: rmtree(root, ignore_errors=True))
        target = root / "target"
        target.mkdir()
        for index in range(50):
            (target / f"file-{index}.txt").write_text(f"payload {index}", encoding="utf-8")

        engine = ExternallyEmptiedDeleteEngine(
            filesystem=filesystem,
            log_writer=OperationLogWriter(filesystem),
            logger=logging.getLogger("test.parallel-delete"),
            target=target,
        )
        job = DeleteJob(
            job_id="delete-external",
            requested_at=datetime.now().astimezone(),
            request=DeleteRequest(
                target=target,
                log_file=root / "delete.log",
                profile=DeleteProfile(parallel_enabled=True, parallel_workers=1, delete_root=True),
            ),
        )

        events = []
        result = engine.execute(job, events.append)

        self.assertEqual(result.status, JobStatus.COMPLETED)
        self.assertFalse(target.exists())
        self.assertEqual(result.remaining_items, 0)
        self.assertIn("already empty or removed externally", result.summary)
        self.assertTrue(any("already empty" in event.message for event in events))
        self.assertFalse(any("file-49.txt" in event.message for event in events))

    def test_does_not_log_success_for_every_deleted_file(self) -> None:
        filesystem = LocalFileSystem()
        temp_root = Path(__file__).resolve().parents[1] / ".tmp-tests-delete"
        temp_root.mkdir(exist_ok=True)

        root = temp_root / uuid4().hex
        root.mkdir()
        self.addCleanup(lambda: rmtree(root, ignore_errors=True))
        target = root / "target"
        target.mkdir()
        for index in range(10):
            (target / f"file-{index}.txt").write_text(f"payload {index}", encoding="utf-8")

        engine = ParallelDeleteEngine(
            filesystem=filesystem,
            log_writer=OperationLogWriter(filesystem),
            logger=logging.getLogger("test.parallel-delete"),
        )
        job = DeleteJob(
            job_id="delete-log-volume",
            requested_at=datetime.now().astimezone(),
            request=DeleteRequest(
                target=target,
                log_file=root / "delete.log",
                profile=DeleteProfile(parallel_enabled=True, parallel_workers=2, delete_root=True),
            ),
        )

        result = engine.execute(job, lambda event: None)

        self.assertEqual(result.status, JobStatus.COMPLETED)
        log_text = job.request.log_file.read_text(encoding="utf-8")
        self.assertNotIn("Deleted file file-", log_text)
        self.assertIn("Verification complete.", log_text)


if __name__ == "__main__":
    unittest.main()
