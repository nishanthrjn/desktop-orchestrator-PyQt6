"""Pure notebook and cell analysis with deterministic provenance."""

from __future__ import annotations

from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from app.domain.jupyter_extractor_models import (
    NotebookAnalysis, NotebookCellAnalysis, NotebookSource,
)
from app.infrastructure.filesystem.atomic_file_writer import sha256_file


def source_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(str(item) for item in value)
    return ""


class JupyterNotebookAnalyzer:
    def analyze(self, source: NotebookSource, notebook: dict, config: object,
                *, is_cancelled: object = lambda: False,
                on_cell: object = lambda current, total: None) -> NotebookAnalysis:
        cells_raw = notebook.get("cells", [])
        cells: list[NotebookCellAnalysis] = []
        unsupported: set[str] = set()
        has_large_output = False
        for index, cell in enumerate(cells_raw, start=1):
            if is_cancelled():  # type: ignore[operator]
                raise InterruptedError("Notebook analysis was cancelled.")
            cell_type = str(cell.get("cell_type", "raw"))
            text = source_text(cell.get("source", ""))
            outputs = cell.get("outputs", []) if cell_type == "code" else []
            images = 0
            cell_unsupported: set[str] = set()
            for output in outputs:
                if not isinstance(output, dict):
                    cell_unsupported.add("invalid-output")
                    continue
                data = output.get("data", {})
                if isinstance(data, dict):
                    images += sum(key in data for key in ("image/png", "image/jpeg"))
                    for mime in data:
                        if mime not in {
                            "text/plain", "text/markdown", "text/html", "text/csv",
                            "image/png", "image/jpeg",
                        }:
                            cell_unsupported.add(str(mime))
                    if any(
                        len(source_text(value)) > config.safety.max_output_text_chars
                        for key, value in data.items() if str(key).startswith("text/")
                    ):
                        has_large_output = True
            cell_warnings = (
                ("Cell contains output text above the configured limit.",)
                if any(
                    isinstance(output, dict)
                    and len(source_text(output.get("text", "")))
                    > config.safety.max_output_text_chars
                    for output in outputs
                ) else ()
            )
            if cell_warnings:
                has_large_output = True
            unsupported.update(cell_unsupported)
            metadata = cell.get("metadata", {})
            tags = set(metadata.get("tags", [])) if isinstance(metadata.get("tags", []), list) else set()
            hidden = bool(
                {"hide-cell", "hide_input", "remove-cell"} & tags
                or metadata.get("hidden")
                or metadata.get("jupyter", {}).get("source_hidden")
            )
            cells.append(NotebookCellAnalysis(
                cell_index=index, cell_type=cell_type, source=text,
                source_char_count=len(text), output_count=len(outputs),
                image_output_count=images,
                unsupported_output_types=tuple(sorted(cell_unsupported)),
                hidden=hidden, empty=not text.strip() and not outputs,
                warnings=cell_warnings,
            ))
            on_cell(index, len(cells_raw))  # type: ignore[operator]
        metadata = notebook.get("metadata", {})
        language = (
            metadata.get("language_info", {}).get("name")
            or metadata.get("kernelspec", {}).get("language")
            or "python"
        )
        title = Path(source.path).stem.replace("_", " ").strip() or "Notebook"
        markdown = sum(item.cell_type == "markdown" for item in cells)
        code = sum(item.cell_type == "code" for item in cells)
        raw = sum(item.cell_type == "raw" for item in cells)
        output_cells = sum(item.output_count > 0 for item in cells)
        image_count = sum(item.image_output_count for item in cells)
        digest = sha256_file(source.path)
        safety = config.safety
        return NotebookAnalysis(
            notebook_id=str(uuid5(NAMESPACE_URL, f"{source.path.resolve()}:{digest}")),
            source=source, source_sha256=digest, title=title,
            language=str(language).lower(), cells=tuple(cells),
            markdown_cell_count=markdown, code_cell_count=code,
            raw_cell_count=raw, output_cell_count=output_cells,
            image_output_count=image_count,
            unsupported_output_types=tuple(sorted(unsupported)),
            large_notebook=(
                source.file_size > safety.large_notebook_mb * 1024 * 1024
                or has_large_output
            ),
            raw_notebook=notebook,
            warnings=("Large notebook or output detected.",) if (
                source.file_size > safety.large_notebook_mb * 1024 * 1024
                or has_large_output
            ) else (),
        )
