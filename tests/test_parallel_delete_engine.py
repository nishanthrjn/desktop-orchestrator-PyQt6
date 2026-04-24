from __future__ import annotations

import logging
import stat as stat_module
import sys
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


if __name__ == "__main__":
    unittest.main()
