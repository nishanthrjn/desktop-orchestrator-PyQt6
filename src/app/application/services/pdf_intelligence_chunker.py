"""Deterministic page-aware character chunking."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid5

from app.application.services.pdf_intelligence_config import ChunkingSettings
from app.domain.pdf_intelligence_models import ChunkRecord, PdfPageAnalysis

_CHUNK_NAMESPACE = UUID("7d595be7-28e5-4f8f-aa32-4b932229a73a")
_HEADING = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def build_chunks(
    *,
    document_id: str,
    source_pdf: str,
    source_pdf_sha256: str,
    page_texts: tuple[str, ...],
    pages: tuple[PdfPageAnalysis, ...],
    settings: ChunkingSettings,
    created_at: str | None = None,
    path_root: Path | None = None,
) -> tuple[ChunkRecord, ...]:
    if not settings.enabled:
        return ()
    timestamp = created_at or datetime.now(timezone.utc).isoformat()
    if not settings.split_by_page:
        return _build_cross_page_chunks(
            document_id=document_id,
            source_pdf=source_pdf,
            source_pdf_sha256=source_pdf_sha256,
            page_texts=page_texts,
            pages=pages,
            settings=settings,
            timestamp=timestamp,
            path_root=path_root,
        )
    records: list[ChunkRecord] = []
    chunk_index = 0
    for page, text in zip(pages, page_texts, strict=True):
        sections = _split_sections(text) if settings.split_by_headings else [(None, text)]
        for title, section in sections:
            for piece in _bounded_chunks(
                section.strip(), settings.chunk_size_chars, settings.chunk_overlap_chars
            ):
                if not piece:
                    continue
                chunk_index += 1
                chunk_id = str(
                    uuid5(
                        _CHUNK_NAMESPACE,
                        f"{document_id}:{page.page_number}:{chunk_index}:{piece}",
                    )
                )
                records.append(
                    ChunkRecord(
                        chunk_id=chunk_id,
                        document_id=document_id,
                        source_pdf=source_pdf,
                        source_pdf_sha256=source_pdf_sha256,
                        page_number_start=page.page_number,
                        page_number_end=page.page_number,
                        section_title=title,
                        chunk_index=chunk_index,
                        text=piece,
                        character_count=len(piece),
                        extraction_method=page.extraction_method,
                        page_classification=page.classification.value,
                        assets=tuple(
                            _display_path(asset.path, path_root)
                            for asset in page.extracted_images
                        ),
                        tables=tuple(
                            _display_path(table.path, path_root)
                            for table in page.extracted_tables
                        ),
                        warnings=page.warnings,
                        created_at=timestamp,
                    )
                )
    return tuple(records)


def _split_sections(text: str) -> list[tuple[str | None, str]]:
    matches = list(_HEADING.finditer(text))
    if not matches:
        return [(None, text)]
    sections: list[tuple[str | None, str]] = []
    if matches[0].start() > 0:
        sections.append((None, text[: matches[0].start()]))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections.append((match.group(2).strip(), text[match.start() : end]))
    return sections


def _bounded_chunks(text: str, size: int, overlap: int) -> list[str]:
    return [piece for _, _, piece in _bounded_chunk_spans(text, size, overlap)]


def _bounded_chunk_spans(
    text: str, size: int, overlap: int
) -> list[tuple[int, int, str]]:
    if len(text) <= size:
        return [(0, len(text), text)] if text else []
    chunks: list[tuple[int, int, str]] = []
    start = 0
    in_fence = False
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            newline = text.rfind("\n", start + max(1, size // 2), end)
            if newline > start:
                end = newline
        piece = text[start:end].strip()
        if piece.count("```") % 2:
            in_fence = not in_fence
        if in_fence and end < len(text):
            fence_end = text.find("```", end)
            if fence_end != -1 and fence_end + 3 - start <= size * 2:
                end = fence_end + 3
                piece = text[start:end].strip()
                in_fence = False
        chunks.append((start, end, piece))
        if end >= len(text):
            break
        next_start = max(start + 1, end - overlap)
        start = next_start
    return chunks


def _build_cross_page_chunks(
    *,
    document_id: str,
    source_pdf: str,
    source_pdf_sha256: str,
    page_texts: tuple[str, ...],
    pages: tuple[PdfPageAnalysis, ...],
    settings: ChunkingSettings,
    timestamp: str,
    path_root: Path | None,
) -> tuple[ChunkRecord, ...]:
    combined_parts: list[str] = []
    page_spans: list[tuple[int, int, PdfPageAnalysis]] = []
    cursor = 0
    for page, text in zip(pages, page_texts, strict=True):
        if combined_parts:
            combined_parts.append("\n\n")
            cursor += 2
        start = cursor
        combined_parts.append(text)
        cursor += len(text)
        page_spans.append((start, cursor, page))
    combined = "".join(combined_parts)
    records: list[ChunkRecord] = []
    for index, (start, end, piece) in enumerate(
        _bounded_chunk_spans(
            combined, settings.chunk_size_chars, settings.chunk_overlap_chars
        ),
        start=1,
    ):
        touched = [
            page
            for page_start, page_end, page in page_spans
            if page_start < end and page_end > start
        ]
        if not touched or not piece:
            continue
        classifications = {page.classification.value for page in touched}
        methods = {page.extraction_method for page in touched}
        heading = _HEADING.search(piece) if settings.split_by_headings else None
        chunk_id = str(
            uuid5(
                _CHUNK_NAMESPACE,
                f"{document_id}:{touched[0].page_number}:{index}:{piece}",
            )
        )
        records.append(
            ChunkRecord(
                chunk_id=chunk_id,
                document_id=document_id,
                source_pdf=source_pdf,
                source_pdf_sha256=source_pdf_sha256,
                page_number_start=touched[0].page_number,
                page_number_end=touched[-1].page_number,
                section_title=heading.group(2).strip() if heading else None,
                chunk_index=index,
                text=piece,
                character_count=len(piece),
                extraction_method=(
                    next(iter(methods)) if len(methods) == 1 else "mixed"
                ),
                page_classification=(
                    next(iter(classifications))
                    if len(classifications) == 1
                    else "mixed"
                ),
                assets=tuple(
                    _display_path(asset.path, path_root)
                    for page in touched
                    for asset in page.extracted_images
                ),
                tables=tuple(
                    _display_path(table.path, path_root)
                    for page in touched
                    for table in page.extracted_tables
                ),
                warnings=tuple(
                    warning for page in touched for warning in page.warnings
                ),
                created_at=timestamp,
            )
        )
    return tuple(records)


def _display_path(path: Path, root: Path | None) -> str:
    if root is not None:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            pass
    return str(path)
