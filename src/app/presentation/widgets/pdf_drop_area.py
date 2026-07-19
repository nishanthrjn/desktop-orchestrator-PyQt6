"""Reusable local PDF drag-and-drop target."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel


class PdfDropArea(QLabel):
    paths_dropped = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__("Drop PDF files here")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAcceptDrops(True)
        self.setMinimumHeight(70)
        self.setObjectName("pdfDropArea")
        self.setStyleSheet(
            "QLabel#pdfDropArea { border: 1px dashed #718096; "
            "border-radius: 6px; padding: 14px; }"
        )

    def dragEnterEvent(self, event: object) -> None:
        mime_data = event.mimeData()  # type: ignore[attr-defined]
        if mime_data.hasUrls() and any(url.isLocalFile() for url in mime_data.urls()):
            event.acceptProposedAction()  # type: ignore[attr-defined]
        else:
            event.ignore()  # type: ignore[attr-defined]

    def dropEvent(self, event: object) -> None:
        paths = tuple(
            Path(url.toLocalFile())
            for url in event.mimeData().urls()  # type: ignore[attr-defined]
            if url.isLocalFile()
        )
        if paths:
            self.paths_dropped.emit(paths)
            event.acceptProposedAction()  # type: ignore[attr-defined]
