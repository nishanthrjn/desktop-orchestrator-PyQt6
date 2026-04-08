"""Robocopy output parsing with graceful degradation."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ParsedRobocopyLine:
    """Best-effort parsed information from a robocopy output line."""

    message: str
    percent: int | None = None
    current_item: str | None = None
    summary_key: str | None = None


class RobocopyOutputParser:
    """Parse useful robocopy output hints without depending on one rigid format."""

    _PERCENT_PATTERN = re.compile(r"(?<!\d)(\d{1,3})(?:\.\d+)?%")
    _SUMMARY_PATTERN = re.compile(r"^\s*(Dirs|Files|Bytes|Times|Ended)\s*:\s*(.+)$", re.IGNORECASE)

    def parse(self, line: str) -> ParsedRobocopyLine | None:
        stripped = line.strip()
        if not stripped:
            return None

        percent = self._extract_percent(stripped)
        current_item = self._extract_current_item(stripped, percent)
        summary_match = self._SUMMARY_PATTERN.match(stripped)
        if summary_match:
            key = summary_match.group(1).title()
            value = summary_match.group(2).strip()
            return ParsedRobocopyLine(
                message=f"{key}: {value}",
                percent=percent,
                current_item=current_item,
                summary_key=key,
            )

        return ParsedRobocopyLine(
            message=stripped,
            percent=percent,
            current_item=current_item,
        )

    def _extract_percent(self, line: str) -> int | None:
        match = self._PERCENT_PATTERN.search(line)
        if match is None:
            return None
        value = int(match.group(1))
        return max(0, min(100, value))

    def _extract_current_item(self, line: str, percent: int | None) -> str | None:
        if percent is None:
            return None
        match = self._PERCENT_PATTERN.search(line)
        if match is None:
            return None
        tail = line[match.end():].strip(" -")
        if not tail:
            return None
        parts = tail.split()
        return parts[-1] if parts else None
