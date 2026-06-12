"""Tests for the PDF converter pipeline and its interaction with the merger."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import logging

from app.application.services.pdf2md_config import MergeConfig, Pdf2MdConfig
from app.domain.pdf2md_models import ConversionSummary, ExtractionDocument, MergeResult
from app.infrastructure.pdf2md.converter import PdfConverter
from app.infrastructure.pdf2md.merger import MarkdownMerger

_logger = logging.getLogger("test_converter")


def _make_extraction_doc(text: str = "# Test\n\nContent.") -> ExtractionDocument:
    return ExtractionDocument(markdown_text=text, images=(), warnings=())


def _make_config(merge_enabled: bool = False, keep_individual: bool = True) -> Pdf2MdConfig:
    from app.application.services.pdf2md_config import (
        MarkerConfig, MergeConfig, OcrConfig, OutputConfig, PreprocessingConfig,
        SortConfig, TablesConfig,
    )
    return Pdf2MdConfig(
        engine="pymupdf",
        marker=MarkerConfig(),
        tables=TablesConfig(),
        ocr=OcrConfig(),
        output=OutputConfig(),
        preprocessing=PreprocessingConfig(),
        merge=MergeConfig(
            enable=merge_enabled,
            output_filename="combined.md",
            toc=False,
            insert_separators=False,
            keep_individual=keep_individual,
        ),
    )


class ConverterMergerInteractionTests(unittest.TestCase):
    """Verify merger is called (or not) based on config and flag."""

    def _run_with_mock_extractor(
        self,
        pdf_files: list[Path],
        config: Pdf2MdConfig,
        output_dir: Path,
        do_merge: bool = False,
    ) -> tuple[ConversionSummary, MagicMock]:
        mock_merger = MagicMock(spec=MarkdownMerger)
        mock_merger.merge.return_value = MergeResult(
            output_file=output_dir / "combined.md",
            input_count=len(pdf_files),
            succeeded=True,
        )

        mock_extractor = MagicMock()
        mock_extractor.is_available.return_value = True
        mock_extractor.extract.return_value = _make_extraction_doc()

        converter = PdfConverter(merger=mock_merger, logger=_logger)

        with patch(
            "app.infrastructure.pdf2md.converter.get_extractor",
            return_value=mock_extractor,
        ), patch(
            "app.infrastructure.pdf2md.converter._save_assets",
        ):
            summary = converter.convert(
                pdf_files[0].parent if pdf_files else output_dir,
                output_dir,
                config,
                do_merge=do_merge,
            )

        return summary, mock_merger

    def test_merger_not_called_when_merge_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdf = root / "doc.pdf"
            pdf.write_bytes(b"%PDF")
            out_dir = root / "out"
            out_dir.mkdir()

            config = _make_config(merge_enabled=False)
            summary, mock_merger = self._run_with_mock_extractor([pdf], config, out_dir, do_merge=False)

            mock_merger.merge.assert_not_called()
            self.assertIsNone(summary.merge_result)

    def test_merger_called_when_do_merge_flag_set(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdf = root / "doc.pdf"
            pdf.write_bytes(b"%PDF")
            out_dir = root / "out"
            out_dir.mkdir()

            config = _make_config(merge_enabled=False)
            summary, mock_merger = self._run_with_mock_extractor([pdf], config, out_dir, do_merge=True)

            mock_merger.merge.assert_called_once()
            self.assertIsNotNone(summary.merge_result)

    def test_merger_called_when_config_merge_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdf = root / "doc.pdf"
            pdf.write_bytes(b"%PDF")
            out_dir = root / "out"
            out_dir.mkdir()

            config = _make_config(merge_enabled=True)
            summary, mock_merger = self._run_with_mock_extractor([pdf], config, out_dir)

            mock_merger.merge.assert_called_once()

    def test_individual_files_deleted_when_keep_individual_false(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdf = root / "doc.pdf"
            pdf.write_bytes(b"%PDF")
            out_dir = root / "out"
            out_dir.mkdir()

            md_file = out_dir / "doc.md"
            md_file.write_text("# Doc", encoding="utf-8")

            mock_merger = MagicMock(spec=MarkdownMerger)
            mock_merger.merge.return_value = MergeResult(
                output_file=out_dir / "combined.md",
                input_count=1,
                succeeded=True,
            )
            mock_extractor = MagicMock()
            mock_extractor.is_available.return_value = True

            doc = ExtractionDocument(markdown_text="# Doc\nContent.", images=(), warnings=())
            mock_extractor.extract.return_value = doc

            config = _make_config(merge_enabled=True, keep_individual=False)
            converter = PdfConverter(merger=mock_merger, logger=_logger)

            with patch(
                "app.infrastructure.pdf2md.converter.get_extractor",
                return_value=mock_extractor,
            ), patch("app.infrastructure.pdf2md.converter._save_assets"):
                converter.convert(root, out_dir, config)

            self.assertFalse(md_file.exists(), "Individual .md file should have been deleted.")

    def test_individual_files_kept_when_merge_fails(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdf = root / "doc.pdf"
            pdf.write_bytes(b"%PDF")
            out_dir = root / "out"
            out_dir.mkdir()

            md_file = out_dir / "doc.md"
            md_file.write_text("# Doc", encoding="utf-8")

            mock_merger = MagicMock(spec=MarkdownMerger)
            mock_merger.merge.side_effect = RuntimeError("Merge boom")

            mock_extractor = MagicMock()
            mock_extractor.is_available.return_value = True
            mock_extractor.extract.return_value = ExtractionDocument(
                markdown_text="# Doc", images=(), warnings=()
            )

            config = _make_config(merge_enabled=True, keep_individual=False)
            converter = PdfConverter(merger=mock_merger, logger=_logger)

            with patch(
                "app.infrastructure.pdf2md.converter.get_extractor",
                return_value=mock_extractor,
            ), patch("app.infrastructure.pdf2md.converter._save_assets"):
                summary = converter.convert(root, out_dir, config)

            self.assertTrue(md_file.exists(), "Individual file must survive a failed merge.")
            self.assertIsNone(summary.merge_result)


class ConverterNoPdfTests(unittest.TestCase):
    def test_no_pdfs_returns_zero_summary(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out_dir = root / "out"
            out_dir.mkdir()
            config = _make_config()
            mock_merger = MagicMock(spec=MarkdownMerger)
            converter = PdfConverter(merger=mock_merger, logger=_logger)
            summary = converter.convert(root, out_dir, config)
            self.assertEqual(summary.total_pdfs, 0)
            self.assertEqual(summary.converted, 0)
            mock_merger.merge.assert_not_called()


if __name__ == "__main__":
    unittest.main()
