from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.domain.enums import MessageLevel, PdfFileStatus
from app.domain.pdf_export_models import PdfDocumentInfo, PdfExportProgress
from app.presentation.models.pdf_export_table_model import PdfExportTableModel


class PdfExportTableModelTests(unittest.TestCase):
    def test_add_prevents_duplicates_and_progress_updates_row(self) -> None:
        model = PdfExportTableModel()
        info = PdfDocumentInfo(Path("document.pdf"), 4, 10, 1)
        model.add_documents((info, info))
        self.assertEqual(model.rowCount(), 1)

        model.update_progress(
            PdfExportProgress(
                level=MessageLevel.INFO,
                activity="Rendering",
                current_pdf=info.path,
                current_page=2,
                current_pdf_pages=4,
                current_pdf_successful_pages=1,
                current_pdf_skipped_pages=1,
                current_pdf_failed_pages=0,
                file_status=PdfFileStatus.CONVERTING,
            )
        )

        self.assertEqual(model.data(model.index(0, 3)), "Converting")
        self.assertEqual(model.data(model.index(0, 4)), "50%")
        self.assertEqual(model.data(model.index(0, 5)), 1)
        self.assertEqual(model.data(model.index(0, 6)), 1)


if __name__ == "__main__":
    unittest.main()
