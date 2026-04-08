from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import CopyPlanAction, JobStatus, MessageLevel, OverwritePolicy
from app.domain.models import CopyPlan, CopyProgressEvent, FileEntry, PlannedCopyItem
from app.infrastructure.filesystem.local_filesystem import LocalFileSystem
from app.infrastructure.filesystem.selective_copy_service import BufferedSelectiveCopyService
from app.infrastructure.logging.operation_log_writer import OperationLogWriter


class BufferedSelectiveCopyServiceTests(unittest.TestCase):
    def test_copies_copyable_items_and_skips_planned_skips(self) -> None:
        filesystem = LocalFileSystem()
        service = BufferedSelectiveCopyService(filesystem, OperationLogWriter(filesystem), buffer_size=4)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_root = root / "source"
            destination_root = root / "destination"
            (source_root / "nested").mkdir(parents=True)
            copy_me = source_root / "nested" / "copy-me.txt"
            skip_me = source_root / "nested" / "skip-me.txt"
            copy_me.write_text("copy payload", encoding="utf-8")
            skip_me.write_text("skip payload", encoding="utf-8")

            plan = CopyPlan(
                planned_items=(
                    PlannedCopyItem(
                        source_file=FileEntry(copy_me, Path("nested") / "copy-me.txt", copy_me.stat().st_size, datetime.now().astimezone()),
                        destination_path=destination_root / "nested" / "copy-me.txt",
                        action=CopyPlanAction.COPY,
                    ),
                    PlannedCopyItem(
                        source_file=FileEntry(skip_me, Path("nested") / "skip-me.txt", skip_me.stat().st_size, datetime.now().astimezone()),
                        destination_path=destination_root / "nested" / "skip-me.txt",
                        action=CopyPlanAction.SKIP,
                        reason="Existing file retained.",
                    ),
                ),
                bytes_to_copy=copy_me.stat().st_size,
                folder_creations=(destination_root / "nested",),
                overwrite_policy=OverwritePolicy.SKIP,
            )

            events: list[CopyProgressEvent] = []
            result = service.execute(
                job_id="copy1234",
                plan=plan,
                log_file=root / "copy.log",
                on_event=events.append,
                is_cancelled=lambda: False,
            )

            self.assertEqual(result.status, JobStatus.COMPLETED)
            self.assertEqual(result.level, MessageLevel.WARNING)
            self.assertEqual(result.copied_files, 1)
            self.assertEqual(result.skipped_files, 1)
            self.assertTrue((destination_root / "nested" / "copy-me.txt").exists())
            self.assertFalse((destination_root / "nested" / "skip-me.txt").exists())
            self.assertGreaterEqual(len(events), 2)


if __name__ == "__main__":
    unittest.main()
