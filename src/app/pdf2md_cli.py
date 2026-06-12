"""CLI for PDF-to-Markdown conversion and Markdown merging.

Usage:
    pdf2md convert INPUT OUTPUT [OPTIONS]
    pdf2md merge INPUT_DIR OUTPUT_FILE [OPTIONS]
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

try:
    import typer
except ImportError:
    print(
        "Typer is not installed. Install it with: pip install typer\n"
        "Or install the full set: pip install 'robocopy-orchestrator[pdf2md]'",
        file=sys.stderr,
    )
    sys.exit(1)

from app.application.services.pdf2md_config import (
    MergeConfig,
    Pdf2MdConfig,
    Pdf2MdConfigError,
    SortConfig,
    default_config,
    load_config,
)
from app.application.use_cases.convert_pdfs import ConvertPdfsUseCase
from app.application.use_cases.merge_markdowns import MergeMarkdownsUseCase
from app.domain.enums import MessageLevel
from app.domain.errors import DomainError
from app.domain.pdf2md_models import Pdf2MdProgressEvent
from app.infrastructure.pdf2md.converter import PdfConverter
from app.infrastructure.pdf2md.merger import MarkdownMerger

app = typer.Typer(
    name="pdf2md",
    help="Convert PDFs to Markdown and merge Markdown files.",
    add_completion=False,
)


def _make_logger(verbose: bool) -> logging.Logger:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    return logging.getLogger("pdf2md")


def _progress_callback(verbose: bool) -> object:
    def on_event(event: Pdf2MdProgressEvent) -> None:
        if event.level == MessageLevel.ERROR:
            typer.echo(f"[ERROR] {event.message}", err=True)
        elif event.level == MessageLevel.WARNING:
            typer.echo(f"[WARN]  {event.message}")
        else:
            if verbose or event.percent is not None:
                percent_str = f" [{event.percent}%]" if event.percent is not None else ""
                typer.echo(f"[INFO]{percent_str} {event.message}")

    return on_event


def _load_or_default(config_path: Optional[Path]) -> Pdf2MdConfig:
    if config_path is None:
        return default_config()
    try:
        return load_config(config_path)
    except Pdf2MdConfigError as exc:
        typer.echo(f"Config error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def convert(
    input: Path = typer.Argument(..., help="PDF file or directory to convert."),
    output: Path = typer.Argument(..., help="Output directory for Markdown files."),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to YAML config file."),
    recursive: bool = typer.Option(True, "--recursive/--no-recursive", help="Recurse into sub-directories."),
    merge: bool = typer.Option(False, "--merge", is_flag=True, help="Merge Markdown files after conversion."),
    engine: Optional[str] = typer.Option(None, "--engine", "-e", help="Extraction engine: pymupdf or marker."),
    verbose: bool = typer.Option(False, "--verbose", "-v", is_flag=True),
) -> None:
    """Convert PDF files to Markdown."""
    logger = _make_logger(verbose)
    cfg = _load_or_default(config)

    if engine is not None:
        if engine not in ("pymupdf", "marker"):
            typer.echo(f"Unknown engine {engine!r}. Use 'pymupdf' or 'marker'.", err=True)
            raise typer.Exit(code=1)
        from dataclasses import replace
        cfg = replace(cfg, engine=engine)

    converter = PdfConverter(merger=MarkdownMerger(logger), logger=logger)
    use_case = ConvertPdfsUseCase(converter=converter, logger=logger)

    on_event = _progress_callback(verbose)

    try:
        summary = use_case.execute(
            str(input),
            str(output),
            cfg,
            recursive=recursive,
            do_merge=merge,
            on_event=on_event,  # type: ignore[arg-type]
        )
    except DomainError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"\nDone: {summary.converted}/{summary.total_pdfs} PDFs converted, "
        f"{summary.failed} failed, {summary.total_images} image(s)."
    )
    if summary.merge_result is not None:
        mr = summary.merge_result
        typer.echo(
            f"Merged {mr.input_count} files → {mr.output_file} "
            f"({mr.copied_assets} assets, {mr.missing_assets} missing)."
        )
        if mr.warnings:
            for w in mr.warnings:
                typer.echo(f"[WARN] {w}")

    if summary.failed > 0:
        raise typer.Exit(code=2)


@app.command()
def merge(
    input_dir: Path = typer.Argument(..., help="Directory containing .md files to merge."),
    output_file: Path = typer.Argument(..., help="Output combined Markdown file path."),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to YAML config file."),
    toc: Optional[bool] = typer.Option(None, "--toc/--no-toc", help="Generate table of contents."),
    toc_depth: Optional[int] = typer.Option(None, "--toc-depth", min=1, max=6, help="Maximum heading depth in ToC."),
    asset_handling: Optional[str] = typer.Option(None, "--asset-handling", help="copy, move, or symlink."),
    asset_dir: Optional[str] = typer.Option(None, "--asset-dir", help="Name of unified assets subdirectory."),
    sort_by: Optional[str] = typer.Option(None, "--sort-by", help="filename, metadata, or custom."),
    verbose: bool = typer.Option(False, "--verbose", "-v", is_flag=True),
) -> None:
    """Merge existing Markdown files into a single combined document."""
    logger = _make_logger(verbose)
    cfg = _load_or_default(config)
    merge_cfg = cfg.merge

    try:
        sort_config = SortConfig(
            by=sort_by if sort_by is not None else merge_cfg.sort.by,
            custom_order=merge_cfg.sort.custom_order,
        )
        merge_cfg = MergeConfig(
            enable=True,
            output_filename=output_file.name,
            document_title=merge_cfg.document_title,
            toc=toc if toc is not None else merge_cfg.toc,
            toc_depth=toc_depth if toc_depth is not None else merge_cfg.toc_depth,
            insert_separators=merge_cfg.insert_separators,
            asset_handling=asset_handling if asset_handling is not None else merge_cfg.asset_handling,
            asset_dir=asset_dir if asset_dir is not None else merge_cfg.asset_dir,
            keep_individual=merge_cfg.keep_individual,
            sort=sort_config,
        )
    except ValueError as exc:
        typer.echo(f"Invalid option: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    merger = MarkdownMerger(logger)
    use_case = MergeMarkdownsUseCase(merger=merger, logger=logger)
    on_event = _progress_callback(verbose)

    try:
        result = use_case.execute(
            str(input_dir),
            str(output_file),
            merge_cfg,
            on_event=on_event,  # type: ignore[arg-type]
        )
    except DomainError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"\nDone: {result.input_count} files merged → {result.output_file.name} "
        f"({result.copied_assets} assets, {result.missing_assets} missing)."
    )
    if result.warnings:
        for w in result.warnings:
            typer.echo(f"[WARN] {w}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
