"""Code-block-aware Markdown helpers.

All functions that transform or inspect Markdown text track fenced code blocks
(``` or ~~~) so they never mutate content inside them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

_FENCED_RE = re.compile(r"^(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+?)(\s+['\"][^'\"]*['\"])?\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+\.md)\)")
_ABS_URL_RE = re.compile(r"^(https?://|data:|/)")


def _split_lines(text: str) -> list[str]:
    """Split preserving line endings."""
    return text.splitlines(keepends=True)


def _is_closing_fence(line: str, fence: str) -> bool:
    stripped = line.rstrip("\r\n").rstrip()
    return bool(stripped) and stripped == fence or (
        len(stripped) >= len(fence)
        and stripped.startswith(fence)
        and not stripped[len(fence):].strip()
    )


def iterate_lines_aware(text: str) -> Iterator[tuple[str, bool]]:
    """Yield ``(line, in_code_block)`` pairs.

    The opening fence line itself is yielded with ``in_code_block=False``.
    All subsequent lines up to and including the closing fence are yielded
    with ``in_code_block=True``.
    """
    in_block = False
    fence = ""
    for line in _split_lines(text):
        stripped = line.rstrip("\r\n").rstrip()
        m = _FENCED_RE.match(stripped) if not in_block else None
        if m:
            fence = stripped[: len(m.group(1))]  # exact fence sequence
            in_block = True
            yield line, False
        elif in_block:
            yield line, True
            if _is_closing_fence(line, fence):
                in_block = False
                fence = ""
        else:
            yield line, False


def normalize_headings(text: str, shift: int) -> str:
    """Shift all heading levels by ``shift`` outside fenced code blocks.

    Headings are clamped to level 6.  Shift of 0 returns the text unchanged.
    """
    if shift == 0:
        return text

    result: list[str] = []
    for line, in_code in iterate_lines_aware(text):
        if in_code:
            result.append(line)
            continue
        m = _HEADING_RE.match(line.rstrip("\r\n"))
        if m:
            hashes = m.group(1)
            rest = m.group(2)
            new_level = min(6, max(1, len(hashes) + shift))
            eol = "\n" if line.endswith("\n") else ""
            result.append(f"{'#' * new_level} {rest}{eol}")
        else:
            result.append(line)
    return "".join(result)


def minimum_heading_level(text: str) -> int | None:
    """Return the minimum heading level present outside code blocks, or None."""
    min_level: int | None = None
    for line, in_code in iterate_lines_aware(text):
        if in_code:
            continue
        m = _HEADING_RE.match(line.rstrip("\r\n"))
        if m:
            lvl = len(m.group(1))
            if min_level is None or lvl < min_level:
                min_level = lvl
    return min_level


def make_anchor(text: str) -> str:
    """Generate a GitHub-compatible anchor slug from heading text."""
    slug = text.lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"\s+", "-", slug.strip())
    slug = re.sub(r"-+", "-", slug)
    return slug


def collect_headings(text: str, max_depth: int = 6) -> list[tuple[int, str, str]]:
    """Return ``(level, text, anchor)`` for each heading outside code blocks.

    Only headings with level <= `max_depth` are collected.
    """
    result: list[tuple[int, str, str]] = []
    seen_anchors: dict[str, int] = {}
    for line, in_code in iterate_lines_aware(text):
        if in_code:
            continue
        m = _HEADING_RE.match(line.rstrip("\r\n"))
        if m:
            lvl = len(m.group(1))
            if lvl > max_depth:
                continue
            heading_text = m.group(2).strip()
            base_anchor = make_anchor(heading_text)
            count = seen_anchors.get(base_anchor, 0)
            anchor = base_anchor if count == 0 else f"{base_anchor}-{count}"
            seen_anchors[base_anchor] = count + 1
            result.append((lvl, heading_text, anchor))
    return result


def rewrite_image_links(
    text: str,
    rewriter: Callable[[str, str, str | None], tuple[str, str, str | None]],
) -> str:
    """Call ``rewriter(alt, src, title)`` for each image link outside code blocks.

    `rewriter` returns a ``(new_alt, new_src, new_title)`` tuple.  If `new_src`
    is an absolute URL or starts with ``data:`` the original link is kept.
    """
    result: list[str] = []
    for line, in_code in iterate_lines_aware(text):
        if in_code:
            result.append(line)
            continue

        def _replace(m: re.Match[str]) -> str:  # noqa: ANN001
            alt = m.group(1)
            src = m.group(2)
            title_part = m.group(3)  # e.g. ' "caption"' or None
            if _ABS_URL_RE.match(src):
                return m.group(0)
            new_alt, new_src, new_title = rewriter(alt, src, title_part)
            if new_title:
                return f"![{new_alt}]({new_src}{new_title})"
            return f"![{new_alt}]({new_src})"

        result.append(_IMAGE_RE.sub(_replace, line))
    return "".join(result)


def find_md_links(text: str) -> list[str]:
    """Return targets of links pointing to .md files, outside code blocks."""
    results: list[str] = []
    for line, in_code in iterate_lines_aware(text):
        if in_code:
            continue
        for m in _MD_LINK_RE.finditer(line):
            target = m.group(2)
            if not _ABS_URL_RE.match(target):
                results.append(target)
    return results


def build_toc(
    sections: list[tuple[str, str, list[tuple[int, str, str]]]],
    *,
    doc_title: str | None,
    toc_depth: int,
) -> str:
    """Build a Markdown table-of-contents string.

    `sections` is a list of ``(stem, section_anchor, headings)`` where
    ``headings`` is the output of ``collect_headings`` for that file.
    Only heading levels up to `toc_depth` are included.
    """
    lines: list[str] = []
    if doc_title:
        lines.append(f"- [{doc_title}](#{make_anchor(doc_title)})")

    for stem, section_anchor, headings in sections:
        lines.append(f"- [{stem}](#{section_anchor})")
        for lvl, heading_text, anchor in headings:
            if lvl > toc_depth:
                continue
            indent = "  " * lvl
            lines.append(f"{indent}- [{heading_text}](#{anchor})")

    return "\n".join(lines)
