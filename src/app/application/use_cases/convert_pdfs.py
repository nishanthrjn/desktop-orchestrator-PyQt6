"""Use case: convert PDF files to Markdown with optional post-merge."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from app.application.services.pdf2md_config import Pdf2MdConfig
from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import DomainError
from app.domain.pdf2md_models import ConversionSummary, Pdf2MdProgressEvent
from app.infrastructure.pdf2md.converter import PdfConverter

_ProgressCallback = Callable[[Pdf2MdProgressEvent], None]


class ConvertPdfsUseCase:
    """Validate inputs and delegate PDF conversion to PdfConverter."""

    def __init__(
        self,
        converter: PdfConverter,
        logger: logging.Logger,
    ) -> None:
        self._converter = converter
        self._logger = logger

    def execute(
        self,
        input_text: str,
        output_dir_text: str,
        config: Pdf2MdConfig,
        *,
        recursive: bool = True,
        do_merge: bool = False,
        on_event: _ProgressCallback | None = None,
    ) -> ConversionSummary:
        """Validate paths and run the PDF-to-Markdown conversion.

        Raises DomainError for invalid inputs.
        """
        input_text = input_text.strip()
        output_dir_text = output_dir_text.strip()

        if not input_text:
            raise DomainError("Input path must not be empty.")
        if not output_dir_text:
            raise DomainError("Output directory must not be empty.")

        input_path = Path(input_text).resolve()
        output_dir = Path(output_dir_text).resolve()

        if not input_path.exists():
            raise DomainError(f"Input path does not exist: {input_path}")

        _assert_no_traversal(output_dir, "output directory")

        self._logger.info(
            "ConvertPdfs: input=%s output_dir=%s engine=%s merge=%s",
            input_path,
            output_dir,
            config.engine,
            do_merge or config.merge.enable,
        )

        try:
            return self._converter.convert(
                input_path,
                output_dir,
                config,
                recursive=recursive,
                do_merge=do_merge,
                on_event=on_event,
            )
        except RuntimeError as exc:
            raise DomainError(str(exc)) from exc


def _assert_no_traversal(path: Path, label: str) -> None:
    for part in path.parts:
        if part == "..":
            raise DomainError(f"{label} must not contain '..': {path}")
