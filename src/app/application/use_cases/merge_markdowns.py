"""Use case: merge existing Markdown files into one combined document."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from app.application.services.pdf2md_config import MergeConfig
from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import DomainError
from app.domain.pdf2md_models import MergeResult, Pdf2MdProgressEvent
from app.infrastructure.pdf2md.merger import MarkdownMerger

_ProgressCallback = Callable[[Pdf2MdProgressEvent], None]


class MergeMarkdownsUseCase:
    """Validate inputs and delegate Markdown merging to MarkdownMerger."""

    def __init__(
        self,
        merger: MarkdownMerger,
        logger: logging.Logger,
    ) -> None:
        self._merger = merger
        self._logger = logger

    def execute(
        self,
        input_dir_text: str,
        output_file_text: str,
        config: MergeConfig,
        on_event: _ProgressCallback | None = None,
    ) -> MergeResult:
        """Validate paths and run the merge.

        Raises DomainError for invalid inputs so the UI/CLI can show a clear
        message without a raw traceback.
        """
        input_dir_text = input_dir_text.strip()
        output_file_text = output_file_text.strip()

        if not input_dir_text:
            raise DomainError("Input directory must not be empty.")
        if not output_file_text:
            raise DomainError("Output file path must not be empty.")

        input_dir = Path(input_dir_text).resolve()
        output_file = Path(output_file_text).resolve()

        if not input_dir.exists():
            raise DomainError(f"Input directory does not exist: {input_dir}")
        if not input_dir.is_dir():
            raise DomainError(f"Input path is not a directory: {input_dir}")
        if not output_file_text.endswith(".md"):
            raise DomainError(f"Output file must end with .md; got {output_file_text!r}")

        if output_file.resolve() == input_dir.resolve():
            raise DomainError("Output file cannot be the same path as the input directory.")

        _assert_no_traversal(output_file, "output file")

        self._logger.info(
            "MergeMarkdowns: input_dir=%s output_file=%s", input_dir, output_file
        )

        try:
            return self._merger.merge(input_dir, output_file, config, on_event)
        except RuntimeError as exc:
            raise DomainError(str(exc)) from exc


def _assert_no_traversal(path: Path, label: str) -> None:
    for part in path.parts:
        if part == "..":
            raise DomainError(f"{label} must not contain '..': {path}")
