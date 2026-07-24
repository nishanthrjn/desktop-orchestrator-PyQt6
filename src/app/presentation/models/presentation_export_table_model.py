"""Table model for selected PowerPoint presentations."""

from __future__ import annotations

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt

from app.application.services.pdf_export_file_naming import canonical_path_key
from app.domain.presentation_export_models import PresentationResult, PresentationSource


class PresentationExportTableModel(QAbstractTableModel):
    HEADERS = ("Filename", "Full path", "Type", "Slides", "Status", "PDF", "Progress",
               "Success", "Skipped", "Failed")

    def __init__(self) -> None:
        super().__init__()
        self._sources: list[PresentationSource] = []
        self._state: dict[str, tuple[str, str, int, int, int, int]] = {}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._sources)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole):
        return self.HEADERS[section] if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal else None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        source = self._sources[index.row()]
        status, pdf, progress, success, skipped, failed = self._state.get(
            canonical_path_key(source.path), ("Ready", "", 0, 0, 0, 0)
        )
        values = (source.path.name, str(source.path), ".pptx", source.slide_count or "",
                  status, pdf, f"{progress}%", success, skipped, failed)
        return values[index.column()]

    def add_sources(self, sources: tuple[PresentationSource, ...]) -> None:
        existing = {canonical_path_key(item.path) for item in self._sources}
        for source in sources:
            if canonical_path_key(source.path) in existing:
                continue
            row = len(self._sources)
            self.beginInsertRows(QModelIndex(), row, row)
            self._sources.append(source)
            self.endInsertRows()
            existing.add(canonical_path_key(source.path))

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if 0 <= row < len(self._sources):
                self.beginRemoveRows(QModelIndex(), row, row)
                source = self._sources.pop(row)
                self._state.pop(canonical_path_key(source.path), None)
                self.endRemoveRows()

    def clear(self) -> None:
        if self._sources:
            self.beginResetModel(); self._sources.clear(); self._state.clear(); self.endResetModel()

    def sources(self) -> tuple[PresentationSource, ...]:
        return tuple(self._sources)

    def source_paths(self) -> tuple[object, ...]:
        return tuple(item.path for item in self._sources)

    def update_progress(self, event: object) -> None:
        if event.current_source is None:
            return
        key = canonical_path_key(event.current_source)
        old = self._state.get(key, ("Ready", "", 0, 0, 0, 0))
        self._state[key] = (event.stage.value.replace("_", " ").title(), old[1],
                            min(100, event.overall_percent), event.successful_images,
                            event.skipped_images, event.failed_images)
        self._emit_key(key)

    def apply_result(self, result: PresentationResult) -> None:
        key = canonical_path_key(result.source)
        self._state[key] = (
            result.status.value,
            str(result.generated_pdf_path) if result.generated_pdf_path else "",
            100, result.successful_images, result.skipped_images, result.failed_images,
        )
        self._emit_key(key)

    def _emit_key(self, key: str) -> None:
        for row, source in enumerate(self._sources):
            if canonical_path_key(source.path) == key:
                self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.HEADERS) - 1)); break

