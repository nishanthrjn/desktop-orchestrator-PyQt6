from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.models import CopyJob, CopyProfile, CopyRequest, FolderCopyJob
from app.infrastructure.robocopy.command_builder import RobocopyCommandBuilder


class RobocopyCommandBuilderTests(unittest.TestCase):
    def test_builds_default_profile_command(self) -> None:
        job = CopyJob(
            job_id="abcd1234",
            requested_at=datetime.now(),
            request=CopyRequest(
                source=Path(r"D:\Source"),
                destination=Path(r"E:\Destination"),
                log_file=Path(r"D:\logs\copy.log"),
                profile=CopyProfile(),
            ),
        )

        command = RobocopyCommandBuilder().build(job)

        self.assertEqual(command[0], "robocopy")
        self.assertIn("/E", command)
        self.assertIn("/Z", command)
        self.assertIn("/MT:16", command)
        self.assertIn("/R:2", command)
        self.assertIn("/W:3", command)
        self.assertIn("/TEE", command)
        self.assertIn(r"/LOG:D:\logs\copy.log", command)

    def test_builds_selected_folder_command_with_appended_log_output(self) -> None:
        folder_job = FolderCopyJob(
            source_folder=Path(r"D:\Projects\PlanAI"),
            destination_folder=Path(r"E:\Backup\Projects\PlanAI"),
        )

        command = RobocopyCommandBuilder().build_selected_folder_command(
            folder_job=folder_job,
            log_file=Path(r"D:\logs\selected-folders.log"),
        )

        self.assertEqual(command[0], "robocopy")
        self.assertEqual(command[1], r"D:\Projects\PlanAI")
        self.assertEqual(command[2], r"E:\Backup\Projects\PlanAI")
        self.assertIn("/E", command)
        self.assertIn("/Z", command)
        self.assertIn("/MT:16", command)
        self.assertIn("/TEE", command)
        self.assertIn(r"/LOG+:D:\logs\selected-folders.log", command)


if __name__ == "__main__":
    unittest.main()
