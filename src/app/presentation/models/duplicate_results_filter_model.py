"""Filter proxy for duplicate-aware review results."""

from __future__ import annotations

from PyQt6.QtCore import QSortFilterProxyModel

from app.domain.enums import FileClassification

from .duplicate_results_table_model import DuplicateResultsTableModel


class DuplicateResultsFilterModel(QSortFilterProxyModel):
    """Filter the results table by review classification."""

    def __init__(self) -> None:
        super().__init__()
        self._filter_name = "All"

    def set_filter_name(self, filter_name: str) -> None:
        self._filter_name = filter_name
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent) -> bool:
        if self._filter_name == "All":
            return True
        model = self.sourceModel()
        if not isinstance(model, DuplicateResultsTableModel):
            return True
        match = model.match_at(source_row)
        mapping = {
            "Non-Duplicates": FileClassification.NON_DUPLICATE,
            "Duplicates": FileClassification.EXACT_DUPLICATE,
            "Conflicts": FileClassification.CONFLICT,
            "Unreadable": FileClassification.UNREADABLE,
        }
        expected = mapping.get(self._filter_name)
        return expected is None or match.classification == expected
