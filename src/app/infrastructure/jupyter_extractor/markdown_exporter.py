"""Convert notebook cells and outputs to clean Markdown without execution."""

from __future__ import annotations

import base64
import binascii
import io
import hashlib
import logging
import re
from pathlib import Path

from PIL import Image

from app.application.services.jupyter_notebook_analyzer import source_text
from app.application.services.pdf_export_file_naming import sanitize_pdf_stem
from app.domain.jupyter_extractor_models import (
    NotebookAnalysis, NotebookAsset, NotebookCellResult,
)
from app.infrastructure.filesystem.atomic_file_writer import AtomicFileWriter
from app.infrastructure.pdf2md.markdown_utils import rewrite_image_links


class NotebookExportCancelled(RuntimeError):
    pass


class NotebookMarkdownExporter:
    def __init__(self, writer: AtomicFileWriter, logger: logging.Logger) -> None:
        self._writer = writer
        self._logger = logger

    def export(self, analysis: NotebookAnalysis, markdown_path: Path, assets_dir: Path,
               config: object, *, is_cancelled: object,
               on_cell: object) -> tuple[str, tuple[NotebookCellResult, ...],
                                          tuple[NotebookAsset, ...],
                                          tuple[tuple[int, str, tuple[str, ...], tuple[str, ...]], ...]]:
        notebook = analysis.raw_notebook
        if not isinstance(notebook, dict):
            raise ValueError("Parsed notebook content is unavailable.")
        header = [
            f"# {analysis.title}",
            "",
            f"Source notebook: `{analysis.source.path.name}`  ",
            f"Cells: {analysis.cell_count}  ",
            f"Markdown cells: {analysis.markdown_cell_count}  ",
            f"Code cells: {analysis.code_cell_count}  ",
            f"Output cells: {analysis.output_cell_count}  ",
            f"Image outputs: {analysis.image_output_count}",
            "",
            "---",
        ]
        sections: list[str] = []
        cell_results: list[NotebookCellResult] = []
        assets: list[NotebookAsset] = []
        chunk_cells: list[tuple[int, str, tuple[str, ...], tuple[str, ...]]] = []
        safe_stem = sanitize_pdf_stem(analysis.source.path.name)
        for cell_analysis, cell in zip(analysis.cells, notebook["cells"], strict=True):
            if is_cancelled():  # type: ignore[operator]
                raise NotebookExportCancelled("Notebook extraction was cancelled.")
            result, section, cell_assets, content_types = self._cell(
                analysis, cell_analysis, cell, safe_stem, assets_dir, config
            )
            cell_results.append(result)
            assets.extend(cell_assets)
            if section:
                sections.append(section)
                chunk_cells.append((
                    cell_analysis.cell_index, section, content_types,
                    tuple(item.path.as_posix() for item in cell_assets),
                ))
            on_cell(cell_analysis.cell_index, analysis.cell_count)  # type: ignore[operator]
        separator = "\n\n---\n\n" if config.markdown.add_separators else "\n\n"
        markdown = "\n".join(header) + "\n\n" + separator.join(sections).rstrip() + "\n"
        if config.output.separate_markdown:
            self._writer.write_text(markdown_path, markdown)
        return markdown, tuple(cell_results), tuple(assets), tuple(chunk_cells)

    def _cell(self, analysis: NotebookAnalysis, item: object, cell: dict,
              safe_stem: str, assets_dir: Path, config: object):
        content = config.content
        if (content.skip_empty_cells and item.empty) or (content.skip_hidden_cells and item.hidden):
            return self._skipped(item), "", (), ()
        cell_type = item.cell_type
        if cell_type == "markdown" and not content.include_markdown_cells:
            return self._skipped(item), "", (), ()
        if cell_type == "code" and not content.include_code_cells:
            return self._skipped(item), "", (), ()
        if cell_type == "raw":
            return self._skipped(item, ("Raw cell excluded.",)), "", (), ()

        title = cell_type.capitalize()
        parts: list[str] = []
        if config.markdown.add_cell_headers:
            parts.append(f"## Cell {item.cell_index} — {title}")
        source = item.source.strip()
        cell_assets: list[NotebookAsset] = []
        warnings: list[str] = []
        types: set[str] = {cell_type}
        if cell_type == "markdown":
            if config.output.extract_images:
                source, linked_assets, linked_warnings = self._copy_markdown_assets(
                    source, analysis.source.path, assets_dir, item.cell_index
                )
                cell_assets.extend(linked_assets)
                warnings.extend(linked_warnings)
            parts.append(source)
        else:
            count = cell.get("execution_count")
            if content.include_execution_counts and count is not None:
                parts.append(f"Execution count: `{count}`")
            fence = _safe_fence(source)
            parts.append(f"{fence}{analysis.language}\n{source}\n{fence}")
            if content.include_outputs:
                output_parts, output_assets, output_warnings, output_types = self._outputs(
                    cell.get("outputs", []), safe_stem, item.cell_index,
                    assets_dir, config
                )
                if output_parts:
                    parts.append("**Output:**\n\n" + "\n\n".join(output_parts))
                cell_assets.extend(output_assets)
                warnings.extend(output_warnings)
                types.update(output_types)
        section = "\n\n".join(part for part in parts if part.strip())
        result = NotebookCellResult(
            cell_index=item.cell_index, cell_type=cell_type,
            source_char_count=item.source_char_count,
            has_outputs=item.output_count > 0, output_count=item.output_count,
            extracted_images=tuple(asset.path.as_posix() for asset in cell_assets),
            included_in_markdown=bool(section), status="included",
            warnings=tuple(warnings),
        )
        return result, section, tuple(cell_assets), tuple(sorted(types))

    def _outputs(self, outputs: list, safe_stem: str, cell_index: int,
                 assets_dir: Path, config: object):
        rendered: list[str] = []
        assets: list[NotebookAsset] = []
        warnings: list[str] = []
        types: set[str] = set()
        seen_text: set[str] = set()
        for output_index, output in enumerate(outputs, start=1):
            if not isinstance(output, dict):
                warnings.append(f"Output {output_index} is not a valid object.")
                continue
            output_type = output.get("output_type")
            if output_type == "stream" and config.content.include_text_outputs:
                text = source_text(output.get("text", "")).strip()
                self._append_text(rendered, seen_text, text, "text")
                types.add("output")
            elif output_type == "error":
                if config.content.include_error_outputs:
                    message = "\n".join(str(line) for line in output.get("traceback", []))
                    message = _strip_ansi(message) or f"{output.get('ename', 'Error')}: {output.get('evalue', '')}"
                    rendered.append(f"> [!WARNING]\n> Notebook error output\n>\n" +
                                    "\n".join(f"> {line}" for line in message.splitlines()))
                    types.add("error")
            elif output_type in {"display_data", "execute_result"}:
                data = output.get("data", {})
                if not isinstance(data, dict):
                    warnings.append(f"Output {output_index} data is invalid.")
                    continue
                if config.output.extract_images and config.content.include_image_outputs:
                    for mime, extension in (("image/png", ".png"), ("image/jpeg", ".jpg")):
                        if mime in data:
                            try:
                                asset = self._image(data[mime], mime, extension, safe_stem,
                                                    cell_index, output_index, assets_dir,
                                                    config.safety.max_embedded_image_mb)
                                assets.append(asset)
                                rendered.append(f"![Output image]({asset.path.as_posix()})")
                                types.add("image")
                            except (ValueError, OSError) as exc:
                                warnings.append(f"Output {output_index} image skipped: {exc}")
                if config.content.include_text_outputs:
                    for mime, language in (
                        ("text/markdown", "markdown"), ("text/plain", "text"),
                        ("text/csv", "csv"), ("text/html", "html"),
                    ):
                        if mime not in data:
                            continue
                        text = source_text(data[mime]).strip()
                        if len(text) > config.safety.max_output_text_chars:
                            warnings.append(f"Output {output_index} {mime} exceeded the text limit.")
                            break
                        if mime == "text/html" and any(
                            key in data for key in ("text/markdown", "text/plain", "text/csv")
                        ):
                            continue
                        if mime == "text/html":
                            text = _sanitize_html(text)
                        self._append_text(rendered, seen_text, text, language)
                        types.add("output")
                        break
            else:
                warnings.append(f"Unsupported output type: {output_type!s}")
        return rendered, assets, warnings, types

    @staticmethod
    def _append_text(rendered: list[str], seen: set[str], text: str, language: str) -> None:
        if not text or text in seen:
            return
        seen.add(text)
        if language == "markdown":
            rendered.append(text)
        else:
            fence = _safe_fence(text)
            rendered.append(f"{fence}{language}\n{text}\n{fence}")

    def _image(self, value: object, mime: str, extension: str, stem: str,
               cell_index: int, output_index: int, assets_dir: Path,
               limit_mb: int) -> NotebookAsset:
        encoded = "".join(source_text(value).split())
        limit = limit_mb * 1024 * 1024
        if len(encoded) > (limit * 4 // 3) + 16:
            raise ValueError("encoded image exceeds configured limit")
        try:
            payload = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("invalid base64 data") from exc
        if not payload or len(payload) > limit:
            raise ValueError("decoded image is empty or exceeds configured limit")
        try:
            with Image.open(io.BytesIO(payload)) as image:
                image.verify()
                if mime == "image/png" and image.format != "PNG":
                    raise ValueError("image data is not PNG")
                if mime == "image/jpeg" and image.format not in {"JPEG", "MPO"}:
                    raise ValueError("image data is not JPEG")
        except Exception as exc:
            raise ValueError(f"image verification failed: {exc}") from exc
        filename = f"{stem}_cell_{cell_index:03d}_output_{output_index:03d}{extension}"
        destination = assets_dir / filename
        self._writer.write_bytes(destination, payload)
        if not destination.is_file() or destination.stat().st_size == 0:
            raise OSError("saved image verification failed")
        relative = Path("..") / "assets" / assets_dir.name / filename
        return NotebookAsset(relative, mime, cell_index, output_index, len(payload))

    def _copy_markdown_assets(self, text: str, source_notebook: Path,
                              assets_dir: Path, cell_index: int):
        assets: list[NotebookAsset] = []
        warnings: list[str] = []
        source_root = source_notebook.parent.resolve()

        def rewrite(alt: str, src: str, title: str | None):
            candidate = (source_root / src).resolve()
            try:
                candidate.relative_to(source_root)
            except ValueError:
                warnings.append(f"Image link escapes notebook folder and was not copied: {src}")
                return alt, src, title
            if not candidate.is_file():
                warnings.append(f"Referenced image was not found: {src}")
                return alt, src, title
            identity = hashlib.sha256(str(candidate).encode("utf-8")).hexdigest()[:8]
            safe_name = (
                f"linked_{cell_index:03d}_{identity}_"
                f"{sanitize_pdf_stem(candidate.name)}{candidate.suffix.lower()}"
            )
            destination = assets_dir / safe_name
            try:
                self._writer.copy_verified(candidate, destination)
            except OSError as exc:
                warnings.append(f"Referenced image could not be copied: {src}: {exc}")
                return alt, src, title
            relative = Path("..") / "assets" / assets_dir.name / safe_name
            assets.append(NotebookAsset(relative, "linked-image", cell_index, 0,
                                        destination.stat().st_size))
            return alt, relative.as_posix(), title

        return rewrite_image_links(text, rewrite), tuple(assets), tuple(warnings)

    @staticmethod
    def _skipped(item: object, warnings: tuple[str, ...] = ()) -> NotebookCellResult:
        return NotebookCellResult(
            cell_index=item.cell_index, cell_type=item.cell_type,
            source_char_count=item.source_char_count,
            has_outputs=item.output_count > 0, output_count=item.output_count,
            status="skipped", warnings=warnings,
        )


def _safe_fence(text: str) -> str:
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)


def _sanitize_html(text: str) -> str:
    """Remove active/irrelevant HTML content before inert fenced output."""
    cleaned = re.sub(
        r"(?is)<(script|style|iframe|object|embed)\b[^>]*>.*?</\1\s*>",
        "",
        text,
    )
    cleaned = re.sub(r"(?is)\s+on[a-z]+\s*=\s*(['\"]).*?\1", "", cleaned)
    return cleaned.strip()
