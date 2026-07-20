"""Deterministic cell-aware notebook chunk generation."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from app.domain.jupyter_extractor_models import NotebookAnalysis, NotebookChunk


def build_notebook_chunks(
    analysis: NotebookAnalysis,
    cell_texts: tuple[tuple[int, str, tuple[str, ...], tuple[str, ...]], ...],
    settings: object,
    *,
    created_at: str | None = None,
) -> tuple[NotebookChunk, ...]:
    if not settings.enabled:
        return ()
    timestamp = created_at or datetime.now(timezone.utc).isoformat()
    if not settings.split_by_cells:
        combined = "\n\n".join(item[1] for item in cell_texts if item[1].strip())
        if not combined:
            return ()
        first = min(item[0] for item in cell_texts)
        last = max(item[0] for item in cell_texts)
        content_types = tuple(sorted({
            content_type for item in cell_texts for content_type in item[2]
        }))
        assets = tuple(asset for item in cell_texts for asset in item[3])
        records: list[NotebookChunk] = []
        for index, piece in enumerate(
            _bounded(combined, settings.chunk_size_chars, settings.chunk_overlap_chars),
            start=1,
        ):
            if not piece.strip():
                continue
            records.append(NotebookChunk(
                chunk_id=str(uuid5(
                    NAMESPACE_URL,
                    f"{analysis.source_sha256}:{first}:{last}:{index}:{piece}",
                )),
                notebook_id=analysis.notebook_id,
                source_notebook=analysis.source.path.name,
                source_sha256=analysis.source_sha256,
                notebook_title=analysis.title,
                cell_index_start=first,
                cell_index_end=last,
                chunk_index=index,
                section_title=None,
                text=piece,
                character_count=len(piece),
                token_estimate=max(1, (len(piece) + 3) // 4),
                content_types=content_types,
                assets=assets,
                warnings=(),
                created_at=timestamp,
            ))
        return tuple(records)
    records: list[NotebookChunk] = []
    index = 0
    for cell_index, text, content_types, assets in cell_texts:
        for section_title, section in _sections(text, settings.split_by_headings):
            for piece in _bounded(section, settings.chunk_size_chars,
                                  settings.chunk_overlap_chars):
                if not piece.strip():
                    continue
                index += 1
                chunk_id = str(uuid5(
                    NAMESPACE_URL,
                    f"{analysis.source_sha256}:{cell_index}:{index}:{piece}",
                ))
                records.append(NotebookChunk(
                    chunk_id=chunk_id,
                    notebook_id=analysis.notebook_id,
                    source_notebook=analysis.source.path.name,
                    source_sha256=analysis.source_sha256,
                    notebook_title=analysis.title,
                    cell_index_start=cell_index,
                    cell_index_end=cell_index,
                    chunk_index=index,
                    section_title=section_title,
                    text=piece,
                    character_count=len(piece),
                    token_estimate=max(1, (len(piece) + 3) // 4),
                    content_types=content_types,
                    assets=assets,
                    warnings=(),
                    created_at=timestamp,
                ))
    return tuple(records)


def _sections(text: str, split: bool) -> list[tuple[str | None, str]]:
    if not split:
        return [(None, text)]
    lines = text.splitlines(keepends=True)
    result: list[tuple[str | None, str]] = []
    current: list[str] = []
    title: str | None = None
    in_fence = False
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
        if not in_fence and stripped.startswith("#") and stripped.lstrip("#").startswith(" "):
            if current:
                result.append((title, "".join(current)))
            title = stripped.lstrip("#").strip()
            current = [line]
        else:
            current.append(line)
    if current:
        result.append((title, "".join(current)))
    return result or [(None, text)]


def _bounded(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text] if text else []
    result: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = text.rfind("\n", start + size // 2, end)
            if boundary > start:
                end = boundary
            piece = text[start:end]
            if piece.count("```") % 2:
                fence_end = text.find("```", end)
                if fence_end >= 0 and fence_end + 3 - start <= size * 2:
                    end = fence_end + 3
        result.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return result
