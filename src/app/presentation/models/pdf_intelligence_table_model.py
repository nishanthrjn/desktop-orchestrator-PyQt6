"""Qt table state for PDF Intelligence documents."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt

from app.application.services.pdf_export_file_naming import canonical_path_key
from app.domain.pdf_export_models import PdfDocumentInfo
from app.domain.pdf_intelligence_models import (
    PdfClassification,
    PdfIntelligenceDocumentResult,
    PdfIntelligenceProgress,
    PdfIntelligenceStatus,
)


@dataclass(slots=True)
class PdfIntelligenceRow:
    info: PdfDocumentInfo
    classification: str = "Not analyzed"
    status: str = PdfIntelligenceStatus.READY.value
    progress: int = 0
    text_pages: int = 0
    ocr_pages: int = 0
    screenshot_pages: int = 0
    failed_pages: int = 0


class PdfIntelligenceTableModel(QAbstractTableModel):
    HEADERS = (
        "Filename",
        "Path",
        "Pages",
        "Type/Class",
        "Status",
        "Progress",
        "Text pages",
        "OCR pages",
        "Screenshot pages",
        "Failed pages",
    )

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[PdfIntelligenceRow] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.HEADERS)
        ):
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        row = self._rows[index.row()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(row.info.path)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        values: tuple[object, ...] = (
            row.info.path.name,
            str(row.info.path),
            row.info.page_count,
            row.classification,
            row.status,
            f"{row.progress}%",
            row.text_pages,
            row.ocr_pages,
            row.screenshot_pages,
            row.failed_pages,
        )
        return values[index.column()]

    def add_documents(self, documents: tuple[PdfDocumentInfo, ...]) -> None:
        existing = {canonical_path_key(row.info.path) for row in self._rows}
        additions = [
            item
            for item in documents
            if canonical_path_key(item.path) not in existing
        ]
        if not additions:
            return
        start = len(self._rows)
        self.beginInsertRows(QModelIndex(), start, start + len(additions) - 1)
        for item in additions:
            self._rows.append(PdfIntelligenceRow(item))
            existing.add(canonical_path_key(item.path))
        self.endInsertRows()

    def remove_rows(self, rows: list[int]) -> None:
        for number in sorted(set(rows), reverse=True):
            if 0 <= number < len(self._rows):
                self.beginRemoveRows(QModelIndex(), number, number)
                self._rows.pop(number)
                self.endRemoveRows()

    def clear(self) -> None:
        if self._rows:
            self.beginResetModel()
            self._rows.clear()
            self.endResetModel()

    def source_infos(self) -> tuple[PdfDocumentInfo, ...]:
        return tuple(row.info for row in self._rows)

    def source_paths(self) -> tuple[Path, ...]:
        return tuple(row.info.path for row in self._rows)

    def reset_progress(self, status: str) -> None:
        for row in self._rows:
            row.status = status
            row.progress = 0
            row.text_pages = row.ocr_pages = row.screenshot_pages = row.failed_pages = 0
        self._all_changed()

    def update_progress(self, progress: PdfIntelligenceProgress) -> None:
        if progress.current_pdf is None:
            return
        number = self._find(progress.current_pdf)
        if number is None:
            return
        row = self._rows[number]
        row.status = progress.phase.value.replace("_", " ").title()
        row.progress = progress.file_percent
        self.dataChanged.emit(self.index(number, 4), self.index(number, 9))

    def apply_result(self, result: PdfIntelligenceDocumentResult) -> None:
        number = self._find(result.source_pdf)
        if number is None:
            return
        row = self._rows[number]
        row.status = result.status.value
        row.progress = 100
        if result.analysis:
            row.classification = result.analysis.classification.value
            row.text_pages = sum(
                page.extraction_method.startswith("direct_text")
                or page.classification == PdfClassification.TEXT_BASED
                for page in result.analysis.pages
            )
            row.ocr_pages = sum(page.ocr_used for page in result.analysis.pages)
            row.screenshot_pages = sum(
                page.screenshot_generated for page in result.analysis.pages
            )
            row.failed_pages = result.analysis.count(PdfClassification.FAILED)
        self.dataChanged.emit(self.index(number, 2), self.index(number, 9))

    def _find(self, path: Path) -> int | None:
        key = canonical_path_key(path)
        return next(
            (
                index
                for index, row in enumerate(self._rows)
                if canonical_path_key(row.info.path) == key
            ),
            None,
        )

    def _all_changed(self) -> None:
        if self._rows:
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self._rows) - 1, len(self.HEADERS) - 1)
            )
