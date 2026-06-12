"""File discovery helpers for PDF conversion and Markdown merge pipelines."""

from __future__ import annotations

from pathlib import Path


def discover_pdfs(input_path: Path, *, recursive: bool = True) -> list[Path]:
    """Return all PDF files under `input_path`.

    If `input_path` is a file, returns it in a single-item list (or empty if not a PDF).
    If `input_path` is a directory, walks it and collects .pdf files.
    """
    if input_path.is_file():
        if input_path.suffix.lower() == ".pdf":
            return [input_path]
        return []

    if not input_path.is_dir():
        return []

    pattern = "**/*.pdf" if recursive else "*.pdf"
    return sorted(
        p for p in input_path.glob(pattern) if p.is_file()
    )


def discover_markdowns(
    directory: Path,
    *,
    output_file: Path | None = None,
    recursive: bool = False,
) -> list[Path]:
    """Return all non-empty .md files in `directory`, excluding `output_file`.

    Files are returned sorted by name.  Empty files (zero bytes) are excluded.
    """
    if not directory.is_dir():
        return []

    pattern = "**/*.md" if recursive else "*.md"
    resolved_output = output_file.resolve() if output_file is not None else None

    results: list[Path] = []
    for p in directory.glob(pattern):
        if not p.is_file():
            continue
        if resolved_output is not None and p.resolve() == resolved_output:
            continue
        if p.stat().st_size == 0:
            continue
        results.append(p)

    return sorted(results, key=lambda p: p.name.lower())
