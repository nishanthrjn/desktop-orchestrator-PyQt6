from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.use_cases.validate_pdf_export_files import ValidatePdfExportFilesUseCase
from app.domain.errors import PdfValidationError
from app.domain.pdf_export_models import PdfDocumentInfo


class RecordingRenderer:
    def get_document_info(self, path: Path) -> PdfDocumentInfo:
        if path.name == "bad.pdf":
            raise PdfValidationError("Corrupted PDF.")
        return PdfDocumentInfo(path=path.resolve(), page_count=3, file_size=10, modified_ns=1)


class PdfExportValidationTests(unittest.TestCase):
    def test_rejects_extension_duplicate_and_corrupted_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            good = root / "good.pdf"
            duplicate = root / "." / "good.pdf"
            text = root / "notes.txt"
            bad = root / "bad.pdf"
            use_case = ValidatePdfExportFilesUseCase(RecordingRenderer())

            results = use_case.execute((good, duplicate, text, bad))

            self.assertTrue(results[0].is_valid)
            self.assertFalse(results[1].is_valid)
            self.assertIn("Already selected", results[1].message)
            self.assertFalse(results[2].is_valid)
            self.assertIn("Only PDF", results[2].message)
            self.assertFalse(results[3].is_valid)
            self.assertIn("Corrupted", results[3].message)

    def test_prevents_duplicate_against_existing_selection(self) -> None:
        path = Path("selected.pdf")
        result = ValidatePdfExportFilesUseCase(RecordingRenderer()).execute(
            (path,),
            (path,),
        )[0]
        self.assertFalse(result.is_valid)
        self.assertEqual(result.message, "Already selected.")


if __name__ == "__main__":
    unittest.main()
