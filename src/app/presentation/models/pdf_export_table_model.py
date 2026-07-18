"""Qt table model for selected PDF export files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt

from app.application.services.pdf_export_file_naming import canonical_path_key
from app.domain.enums import PdfFileStatus
from app.domain.pdf_export_models import PdfConversionResult, PdfDocumentInfo, PdfExportProgress


@dataclass(slots=True)
class PdfExportTableRow:
    info: PdfDocumentInfo
    status: PdfFileStatus = PdfFileStatus.READY
    progress_percent: int = 0
    successful_pages: int = 0
    skipped_pages: int = 0
    failed_pages: int = 0


class PdfExportTableModel(QAbstractTableModel):
    """Own mutable presentation state while domain results remain immutable."""

    HEADERS = (
        "Filename",
        "Full path",
        "Page count",
        "Status",
        "Progress",
        "Successful pages",
        "Skipped pages",
        "Failed pages",
    )

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[PdfExportTableRow] = []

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
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() >= 2:
            return int(Qt.AlignmentFlag.AlignCenter)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        values: tuple[object, ...] = (
            row.info.path.name,
            str(row.info.path),
            row.info.page_count,
            row.status.value,
            f"{row.progress_percent}%",
            row.successful_pages,
            row.skipped_pages,
            row.failed_pages,
        )
        return values[index.column()]

    def add_documents(self, documents: tuple[PdfDocumentInfo, ...]) -> None:
        existing = {canonical_path_key(row.info.path) for row in self._rows}
        additions: list[PdfDocumentInfo] = []
        for item in documents:
            key = canonical_path_key(item.path)
            if key in existing:
                continue
            existing.add(key)
            additions.append(item)
        if not additions:
            return
        start = len(self._rows)
        self.beginInsertRows(QModelIndex(), start, start + len(additions) - 1)
        self._rows.extend(PdfExportTableRow(item) for item in additions)
        self.endInsertRows()

    def remove_rows(self, rows: list[int]) -> None:
        for row_number in sorted(set(rows), reverse=True):
            if 0 <= row_number < len(self._rows):
                self.beginRemoveRows(QModelIndex(), row_number, row_number)
                self._rows.pop(row_number)
                self.endRemoveRows()

    def clear(self) -> None:
        if not self._rows:
            return
        self.beginResetModel()
        self._rows.clear()
        self.endResetModel()

    def reset_progress(self) -> None:
        for row in self._rows:
            row.status = PdfFileStatus.READY
            row.progress_percent = 0
            row.successful_pages = 0
            row.skipped_pages = 0
            row.failed_pages = 0
        self._emit_all_changed()

    def source_infos(self) -> tuple[PdfDocumentInfo, ...]:
        return tuple(row.info for row in self._rows)

    def source_paths(self) -> tuple[Path, ...]:
        return tuple(row.info.path for row in self._rows)

    def update_progress(self, event: PdfExportProgress) -> None:
        if event.current_pdf is None:
            return
        row_number = self._find_row(event.current_pdf)
        if row_number is None:
            return
        row = self._rows[row_number]
        row.status = event.file_status or PdfFileStatus.CONVERTING
        row.progress_percent = event.file_percent
        row.successful_pages = event.current_pdf_successful_pages
        row.skipped_pages = event.current_pdf_skipped_pages
        row.failed_pages = event.current_pdf_failed_pages
        self.dataChanged.emit(
            self.index(row_number, 3),
            self.index(row_number, len(self.HEADERS) - 1),
        )

    def apply_result(self, result: PdfConversionResult) -> None:
        row_number = self._find_row(result.source_pdf)
        if row_number is None:
            return
        row = self._rows[row_number]
        row.status = result.status
        row.progress_percent = 100
        row.successful_pages = result.successful_pages
        row.skipped_pages = result.skipped_pages
        row.failed_pages = result.failed_pages
        self.dataChanged.emit(
            self.index(row_number, 2),
            self.index(row_number, len(self.HEADERS) - 1),
        )

    def _find_row(self, path: Path) -> int | None:
        key = canonical_path_key(path)
        for index, row in enumerate(self._rows):
            if canonical_path_key(row.info.path) == key:
                return index
        return None

    def _emit_all_changed(self) -> None:
        if self._rows:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._rows) - 1, len(self.HEADERS) - 1),
            )
