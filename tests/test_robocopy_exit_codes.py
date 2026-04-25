from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import JobStatus
from app.infrastructure.robocopy.exit_codes import classify_robocopy_exit_code


class RobocopyExitCodeTests(unittest.TestCase):
    def test_treats_zero_to_seven_as_non_fatal(self) -> None:
        self.assertEqual(classify_robocopy_exit_code(0).status, JobStatus.COMPLETED)
        self.assertEqual(classify_robocopy_exit_code(7).status, JobStatus.COMPLETED)
        self.assertFalse(classify_robocopy_exit_code(7).is_failure)

    def test_treats_eight_and_above_as_failure(self) -> None:
        classification = classify_robocopy_exit_code(8)

        self.assertEqual(classification.status, JobStatus.FAILED)
        self.assertTrue(classification.is_failure)

    def test_treats_cancelled_session_as_cancelled(self) -> None:
        classification = classify_robocopy_exit_code(3, cancelled=True)

        self.assertEqual(classification.status, JobStatus.CANCELLED)
        self.assertFalse(classification.is_failure)


if __name__ == "__main__":
    unittest.main()
