from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.application.services.presentation_output_planner import PresentationOutputPlanner
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.presentation_export_models import PresentationSource


class PresentationOutputPlannerTests(unittest.TestCase):
    def test_same_named_sources_get_deterministic_isolated_folders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); destination = root / "out"; destination.mkdir()
            sources = tuple(PresentationSource(root / name / "deck.pptx", 1, 1) for name in ("a", "b"))
            plans = PresentationOutputPlanner().plan(sources, destination, PdfExportOverwritePolicy.SKIP)
            self.assertEqual([item.root.name for item in plans], ["deck", "deck_2"])
            self.assertEqual(plans[0].pdf_dir, destination / "deck" / "pdf")


if __name__ == "__main__": unittest.main()

