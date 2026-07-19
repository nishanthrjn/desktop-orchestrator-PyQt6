from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.application.services.pdf_intelligence_output_planner import (
    PdfIntelligenceOutputPlanner,
    ensure_intelligence_source_marker,
)
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.pdf_export_models import PdfDocumentInfo


def info(path: Path) -> PdfDocumentInfo:
    return PdfDocumentInfo(path=path, page_count=1, file_size=1, modified_ns=1)


class PdfIntelligenceOutputPlannerTests(unittest.TestCase):
    def test_collision_and_unowned_folder_are_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "a" / "same.pdf"
            second = root / "b" / "same.pdf"
            first.parent.mkdir()
            second.parent.mkdir()
            first.write_bytes(b"x")
            second.write_bytes(b"y")
            destination = root / "out"
            destination.mkdir()
            (destination / "same").mkdir()
            plans = PdfIntelligenceOutputPlanner().plan(
                (info(first), info(second)),
                destination,
                PdfExportOverwritePolicy.UNIQUE_FOLDER,
            )
            self.assertEqual(
                [plan.output_directory.name for plan in plans], ["same_2", "same_3"]
            )
            plans[0].output_directory.mkdir()
            ensure_intelligence_source_marker(plans[0].output_directory, first)
            reused = PdfIntelligenceOutputPlanner().plan(
                (info(first),),
                destination,
                PdfExportOverwritePolicy.OVERWRITE,
            )
            self.assertEqual(reused[0].output_directory, plans[0].output_directory)


if __name__ == "__main__":
    unittest.main()
