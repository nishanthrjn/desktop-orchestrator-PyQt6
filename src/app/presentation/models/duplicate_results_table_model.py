"""Table model for duplicate-aware review results."""

from __future__ import annotations

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal

from app.domain.models import DuplicateMatch, ScanResult


class DuplicateResultsTableModel(QAbstractTableModel):
    """Expose scan results with checkbox selection for non-duplicate rows."""

    selection_changed = pyqtSignal()

    _HEADERS = (
        "Select",
        "Source Relative Path",
        "Source Full Path",
        "Size",
        "Classification",
        "Destination Match",
        "Match Reason",
        "Copy Action / Status",
    )

    def __init__(self) -> None:
        super().__init__()
        self._items: list[DuplicateMatch] = []
        self._selected: list[bool] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._HEADERS)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        match = self._items[index.row()]
        column = index.column()

        if role == Qt.ItemDataRole.CheckStateRole and column == 0 and match.is_selectable:
            return Qt.CheckState.Checked if self._selected[index.row()] else Qt.CheckState.Unchecked

        if role in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole}:
            if column == 0:
                return ""
            if column == 1:
                return str(match.source_file.relative_path)
            if column == 2:
                return str(match.source_file.absolute_path)
            if column == 3:
                return self._format_size(match.source_file.size)
            if column == 4:
                return match.classification.value
            if column == 5:
                return "-" if match.destination_file is None else str(match.destination_file.relative_path)
            if column == 6:
                return match.match_reason
            if column == 7:
                return self._status_text(index.row())

        if role == Qt.ItemDataRole.TextAlignmentRole and column in {0, 3, 4, 7}:
            return int(Qt.AlignmentFlag.AlignCenter)

        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        base_flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0 and self._items[index.row()].is_selectable:
            return base_flags | Qt.ItemFlag.ItemIsUserCheckable
        return base_flags

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._HEADERS[section]
        return super().headerData(section, orientation, role)

    def setData(self, index: QModelIndex, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or index.column() != 0 or role != Qt.ItemDataRole.CheckStateRole:
            return False
        if not self._items[index.row()].is_selectable:
            return False
        self._selected[index.row()] = value == Qt.CheckState.Checked
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.DisplayRole])
        self.selection_changed.emit()
        return True

    def set_scan_result(self, scan_result: ScanResult | None) -> None:
        self.beginResetModel()
        if scan_result is None:
            self._items = []
            self._selected = []
        else:
            self._items = list(scan_result.items)
            self._selected = [item.is_selectable for item in self._items]
        self.endResetModel()
        self.selection_changed.emit()

    def clear(self) -> None:
        self.set_scan_result(None)

    def has_results(self) -> bool:
        return bool(self._items)

    def selected_count(self) -> int:
        return sum(1 for selected in self._selected if selected)

    def selected_items(self) -> tuple[DuplicateMatch, ...]:
        return tuple(item for item, selected in zip(self._items, self._selected, strict=False) if selected)

    def select_all_non_duplicates(self) -> None:
        if not self._items:
            return
        self._selected = [item.is_selectable for item in self._items]
        top_left = self.index(0, 0)
        bottom_right = self.index(len(self._items) - 1, 7)
        self.dataChanged.emit(top_left, bottom_right, [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.DisplayRole])
        self.selection_changed.emit()

    def deselect_all(self) -> None:
        if not self._items:
            return
        self._selected = [False for _ in self._items]
        top_left = self.index(0, 0)
        bottom_right = self.index(len(self._items) - 1, 7)
        self.dataChanged.emit(top_left, bottom_right, [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.DisplayRole])
        self.selection_changed.emit()

    def match_at(self, row: int) -> DuplicateMatch:
        return self._items[row]

    def _status_text(self, row: int) -> str:
        match = self._items[row]
        if not match.is_selectable:
            return "Review Only"
        return "Selected" if self._selected[row] else "Available"

    @staticmethod
    def _format_size(size: int) -> str:
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        if size < 1024 * 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB"
        return f"{size / (1024 * 1024 * 1024):.1f} GB"
