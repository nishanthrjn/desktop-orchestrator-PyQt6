"""Markdown merger: combine multiple .md files into one structured document.

Heading normalization, ToC generation, asset resolution, separator insertion,
and cross-reference warnings are all handled here.
"""

from __future__ import annotations

import logging
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from app.application.services.pdf2md_config import MergeConfig, SortConfig
from app.domain.enums import JobStatus, MessageLevel
from app.domain.pdf2md_models import MergeResult, Pdf2MdProgressEvent
from app.infrastructure.pdf2md.assets import AssetHandler
from app.infrastructure.pdf2md.discovery import discover_markdowns
from app.infrastructure.pdf2md.markdown_utils import (
    build_toc,
    collect_headings,
    find_md_links,
    make_anchor,
    minimum_heading_level,
    normalize_headings,
    rewrite_image_links,
)

_ProgressCallback = Callable[[Pdf2MdProgressEvent], None]


def _emit(
    on_event: _ProgressCallback | None,
    message: str,
    level: MessageLevel = MessageLevel.INFO,
    percent: int | None = None,
    current_item: str | None = None,
) -> None:
    if on_event is not None:
        on_event(
            Pdf2MdProgressEvent(
                status=JobStatus.RUNNING,
                level=level,
                message=message,
                percent=percent,
                current_item=current_item,
            )
        )


class MarkdownMerger:
    """Merge a directory of Markdown files into a single combined document."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self._logger = logger or logging.getLogger(__name__)

    def merge(
        self,
        input_dir: Path,
        output_file: Path,
        config: MergeConfig,
        on_event: _ProgressCallback | None = None,
    ) -> MergeResult:
        """Combine .md files from `input_dir` into `output_file`.

        Returns a MergeResult with full accounting.  Never raises for
        recoverable problems (missing assets, md-link warnings) — these are
        logged and accumulated in the result.warnings list.
        """
        _emit(on_event, f"Discovering Markdown files in {input_dir}")

        md_files = discover_markdowns(input_dir, output_file=output_file, recursive=False)
        total_found = len(md_files)
        _emit(on_event, f"Found {total_found} Markdown files.")

        if not md_files:
            _emit(on_event, "No Markdown files to merge.", MessageLevel.WARNING)
            return MergeResult(
                output_file=output_file,
                input_count=0,
                succeeded=True,
            )

        resolved_output = output_file.resolve()
        for f in md_files:
            if f.resolve() == resolved_output:
                raise RuntimeError(
                    f"Circular merge detected: output file {output_file} "
                    "is also listed as an input."
                )

        ordered = _sort_files(md_files, config.sort)
        _emit(on_event, f"Processing {len(ordered)} files.", percent=5)

        assets_output_dir = output_file.parent / config.asset_dir
        asset_handler = AssetHandler(assets_output_dir, config.asset_handling, self._logger)

        warnings: list[str] = []
        missing_assets = 0
        section_parts: list[str] = []
        toc_sections: list[tuple[str, str, list[tuple[int, str, str]]]] = []

        for index, md_path in enumerate(ordered):
            stem = md_path.stem
            section_anchor = make_anchor(stem)
            percent = 5 + int(90 * index / len(ordered))
            _emit(on_event, f"Processing {md_path.name}", percent=percent, current_item=md_path.name)

            raw_text = _safe_read(md_path, self._logger)
            if not raw_text.strip():
                continue

            md_links = find_md_links(raw_text)
            if md_links:
                w = (
                    f"{md_path.name} contains links to other .md files "
                    f"({', '.join(md_links)}); these may need manual correction."
                )
                warnings.append(w)
                self._logger.warning(w)

            min_level = minimum_heading_level(raw_text)
            shift = 2 if (min_level is None or min_level >= 1) else (2 - min_level + 1)
            normalized = normalize_headings(raw_text, shift)

            before_count = asset_handler.handled_count

            def _rewriter(alt: str, src: str, title: str | None) -> tuple[str, str, str | None]:
                new_path = asset_handler.resolve(src, md_path)
                if new_path is None:
                    nonlocal missing_assets
                    missing_assets += 1
                    return alt, src, title
                new_rel = f"{config.asset_dir}/{new_path}"
                return alt, new_rel, title

            rewritten = rewrite_image_links(normalized, _rewriter)
            after_count = asset_handler.handled_count

            file_headings = collect_headings(rewritten, config.toc_depth)
            toc_sections.append((stem, section_anchor, file_headings))

            section_header = f"## {stem}"
            section_parts.append(f"{section_header}\n\n{rewritten.strip()}")

        _emit(on_event, "Assembling combined document.", percent=96)

        doc_title = config.document_title
        lines: list[str] = []
        if doc_title:
            lines.append(f"# {doc_title}\n")
        else:
            lines.append("# combined\n")

        if config.toc and toc_sections:
            lines.append("\n## Table of Contents\n")
            toc_text = build_toc(
                toc_sections,
                doc_title=doc_title,
                toc_depth=config.toc_depth,
            )
            lines.append(toc_text)
            lines.append("\n")

        sep = "\n\n---\n\n" if config.insert_separators else "\n\n"
        lines.append(sep.join(section_parts))

        combined = "\n".join(lines)

        _write_atomic(output_file, combined)

        if missing_assets > 0:
            self._logger.warning("%d asset(s) could not be found during merge.", missing_assets)

        result = MergeResult(
            output_file=output_file,
            input_count=len(ordered),
            skipped_empty_count=total_found - len(ordered),
            copied_assets=asset_handler.handled_count,
            missing_assets=missing_assets,
            warnings=tuple(warnings),
            succeeded=True,
        )
        _emit(on_event, f"Merge complete → {output_file}", percent=100)
        return result


def _sort_files(files: list[Path], sort_config: SortConfig) -> list[Path]:
    if sort_config.by == "filename":
        return sorted(files, key=lambda p: p.name.lower())
    if sort_config.by == "custom":
        order = [name.lower() for name in sort_config.custom_order]
        listed: list[Path] = []
        unlisted: list[Path] = []
        for f in files:
            if f.name.lower() in order or f.stem.lower() in order:
                listed.append(f)
            else:
                unlisted.append(f)
        listed.sort(key=lambda p: _custom_rank(p, order))
        unlisted.sort(key=lambda p: p.name.lower())
        return listed + unlisted
    return sorted(files, key=lambda p: p.name.lower())


def _custom_rank(p: Path, order: list[str]) -> int:
    name_lower = p.name.lower()
    stem_lower = p.stem.lower()
    for i, entry in enumerate(order):
        if entry == name_lower or entry == stem_lower:
            return i
    return len(order)


def _safe_read(path: Path, logger: logging.Logger) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.error("Cannot read %s: %s", path, exc)
        return ""


def _write_atomic(dest: Path, content: str) -> None:
    """Write content to `dest` atomically via a temp file in the same directory."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_path_str = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
    tmp_path = Path(tmp_path_str)
    try:
        with open(tmp_fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        tmp_path.replace(dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
