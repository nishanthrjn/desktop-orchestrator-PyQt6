"""Qt table model for selected notebooks and analysis progress."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt

from app.application.services.pdf_export_file_naming import canonical_path_key
from app.domain.jupyter_extractor_models import NotebookAnalysis, NotebookSource


class JupyterExtractorTableModel(QAbstractTableModel):
    HEADERS = (
        "Filename", "Full path", "Cells", "Markdown", "Code",
        "Output cells", "Images", "Status", "Progress",
    )

    def __init__(self) -> None:
        super().__init__()
        self._sources: list[NotebookSource] = []
        self._analysis: dict[str, NotebookAnalysis] = {}
        self._status: dict[str, tuple[str, int]] = {}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._sources)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        source = self._sources[index.row()]
        key = canonical_path_key(source.path)
        analysis = self._analysis.get(key)
        status, progress = self._status.get(key, ("Pending", 0))
        values = (
            source.path.name, str(source.path), analysis.cell_count if analysis else "",
            analysis.markdown_cell_count if analysis else "",
            analysis.code_cell_count if analysis else "",
            analysis.output_cell_count if analysis else "",
            analysis.image_output_count if analysis else "",
            status, f"{progress}%",
        )
        return values[index.column()]

    def add_paths(self, paths: tuple[Path, ...]) -> tuple[Path, ...]:
        existing = {canonical_path_key(item.path) for item in self._sources}
        added: list[Path] = []
        for path in paths:
            try:
                resolved = path.resolve()
                stat = resolved.stat()
            except OSError:
                continue
            key = canonical_path_key(resolved)
            if resolved.suffix.lower() != ".ipynb" or not resolved.is_file() or key in existing:
                continue
            row = len(self._sources)
            self.beginInsertRows(QModelIndex(), row, row)
            self._sources.append(NotebookSource(resolved, stat.st_size, stat.st_mtime_ns))
            self.endInsertRows()
            existing.add(key)
            added.append(resolved)
        return tuple(added)

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if 0 <= row < len(self._sources):
                self.beginRemoveRows(QModelIndex(), row, row)
                source = self._sources.pop(row)
                key = canonical_path_key(source.path)
                self._analysis.pop(key, None)
                self._status.pop(key, None)
                self.endRemoveRows()

    def clear(self) -> None:
        if not self._sources:
            return
        self.beginResetModel()
        self._sources.clear()
        self._analysis.clear()
        self._status.clear()
        self.endResetModel()

    def sources(self) -> tuple[NotebookSource, ...]:
        return tuple(self._sources)

    def apply_result(self, result: object) -> None:
        key = canonical_path_key(result.source)
        if result.analysis:
            self._analysis[key] = result.analysis
        self._status[key] = (result.status.value.replace("_", " ").title(), 100)
        row = next((i for i, item in enumerate(self._sources)
                    if canonical_path_key(item.path) == key), -1)
        if row >= 0:
            self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.HEADERS) - 1))

    def set_progress(self, source_name: str | None, status: str, percent: int) -> None:
        for row, source in enumerate(self._sources):
            if source_name is None or source.path.name == source_name:
                self._status[canonical_path_key(source.path)] = (status, percent)
                self.dataChanged.emit(self.index(row, 7), self.index(row, 8))
                if source_name:
                    break

