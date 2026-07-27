from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.services.pdf_export_file_naming import (
    OutputPathPlanner,
    canonical_path_key,
    is_path_within,
    page_filename,
    page_number_width,
    sanitize_pdf_stem,
    stitched_filename,
    ensure_source_marker,
)
from app.domain.enums import PdfExportOverwritePolicy
from app.domain.pdf_export_models import ImageOutputFormat, PdfDocumentInfo


def _info(path: Path, pages: int = 1) -> PdfDocumentInfo:
    return PdfDocumentInfo(path=path, page_count=pages, file_size=10, modified_ns=1)


class PdfExportFileNamingTests(unittest.TestCase):
    def test_stitched_filename_uses_sanitized_stem(self) -> None:
        self.assertEqual(
            stitched_filename("lecture_notes"), "lecture_notes_stitched.png"
        )
        self.assertEqual(
            stitched_filename("lecture_notes", ImageOutputFormat.WEBP_LOSSLESS),
            "lecture_notes_stitched.webp",
        )

    def test_stitched_path_can_use_a_format_independent_of_page_images(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / "notes.pdf"; source.write_bytes(b"pdf")
            plan = OutputPathPlanner().plan(
                (_info(source),), root / "out", PdfExportOverwritePolicy.SKIP,
                ImageOutputFormat.PNG,
            )[0]
            self.assertEqual(plan.page_path(1).suffix, ".png")
            self.assertEqual(
                plan.stitched_path(ImageOutputFormat.WEBP_LOSSLESS).suffix, ".webp"
            )

    def test_sanitizes_invalid_reserved_and_trailing_characters(self) -> None:
        self.assertEqual(sanitize_pdf_stem("report: final?.pdf"), "report_final")
        self.assertEqual(sanitize_pdf_stem("CON.pdf"), "CON_pdf")
        self.assertEqual(sanitize_pdf_stem("...pdf"), "pdf")

    def test_preserves_unicode_meaningfully(self) -> None:
        self.assertEqual(sanitize_pdf_stem("Vorlesung_測試.pdf"), "Vorlesung_測試")
        self.assertLessEqual(len(sanitize_pdf_stem(("very-long-" * 40) + ".pdf")), 120)

    def test_page_number_padding(self) -> None:
        self.assertEqual(page_number_width(7), 3)
        self.assertEqual(page_number_width(150), 3)
        self.assertEqual(page_number_width(1250), 4)
        self.assertEqual(page_filename("notes", 7, 1250), "notes_page_0007.png")
        self.assertEqual(
            page_filename("notes", 7, 1250, ImageOutputFormat.WEBP_LOSSLESS),
            "notes_page_0007.webp",
        )

    def test_duplicate_source_names_get_deterministic_folders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "out"
            destination.mkdir()
            sources = (
                _info(root / "a" / "notes.pdf"),
                _info(root / "b" / "notes.pdf"),
                _info(root / "c" / "notes.pdf"),
            )
            plans = OutputPathPlanner().plan(
                sources,
                destination,
                PdfExportOverwritePolicy.SKIP,
            )
            self.assertEqual(
                [plan.output_directory.name for plan in plans],
                ["notes", "notes_2", "notes_3"],
            )

    def test_unique_policy_avoids_existing_folders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            (destination / "notes").mkdir()
            (destination / "notes_2").mkdir()
            source = _info(destination / "source" / "notes.pdf")
            plan = OutputPathPlanner().plan(
                (source,),
                destination,
                PdfExportOverwritePolicy.UNIQUE_FOLDER,
            )[0]
            self.assertEqual(plan.output_directory.name, "notes_3")

    def test_source_marker_prevents_cross_source_folder_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            owned_folder = destination / "notes"
            owned_folder.mkdir()
            ensure_source_marker(owned_folder, destination / "first" / "notes.pdf")
            source = _info(destination / "second" / "notes.pdf")
            plan = OutputPathPlanner().plan(
                (source,),
                destination,
                PdfExportOverwritePolicy.OVERWRITE,
            )[0]
            self.assertEqual(plan.output_directory.name, "notes_2")

    def test_path_safety_and_duplicate_key(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertTrue(is_path_within(root / "child" / "file.png", root))
            self.assertFalse(is_path_within(root.parent / "escape.png", root))
            self.assertEqual(canonical_path_key(root / "a"), canonical_path_key(root / "." / "a"))


if __name__ == "__main__":
    unittest.main()
