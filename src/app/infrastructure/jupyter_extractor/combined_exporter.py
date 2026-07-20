"""Build a combined notebook Markdown document using shared Markdown utilities."""

from __future__ import annotations

from app.infrastructure.pdf2md.markdown_utils import (
    build_toc, collect_headings, make_anchor, minimum_heading_level, normalize_headings,
)


def build_combined_markdown(items: tuple[tuple[str, str], ...], settings: object) -> str:
    sections: list[str] = []
    toc_sections: list[tuple[str, str, list[tuple[int, str, str]]]] = []
    for title, markdown in items:
        body = _remove_notebook_header(markdown).replace("../assets/", "assets/")
        if settings.normalize_headings_for_combined:
            minimum = minimum_heading_level(body)
            shift = 1 if minimum is None else max(0, 3 - minimum)
            body = normalize_headings(body, shift)
        anchor = make_anchor(title)
        toc_sections.append((title, anchor, collect_headings(body, settings.toc_depth)))
        sections.append(f"## {title}\n\n{body.strip()}")
    parts = ["# Combined Jupyter Notebook Extraction", "",
             "Generated from selected notebooks."]
    if settings.toc and toc_sections:
        parts.extend(["", "## Table of Contents", "",
                      build_toc(toc_sections, doc_title=None,
                                toc_depth=settings.toc_depth)])
    if sections:
        parts.extend(["", "---", "", "\n\n---\n\n".join(sections)])
    return "\n".join(parts).rstrip() + "\n"


def _remove_notebook_header(markdown: str) -> str:
    marker = "\n---\n"
    return markdown.split(marker, 1)[1].lstrip() if marker in markdown else markdown

