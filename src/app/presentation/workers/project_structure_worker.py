"""Qt worker for creating project structures off the main thread."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from app.domain.project_structure_models import ProjectStructureCreationResult, ProjectTemplate
from app.infrastructure.project_structure.service import ProjectStructureService


class ProjectStructureCreationWorker(QObject):
    """Run project structure creation on a background thread."""

    finished = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        service: ProjectStructureService,
        target_directory: Path,
        template: ProjectTemplate,
    ) -> None:
        super().__init__()
        self._service = service
        self._target_directory = target_directory
        self._template = template

    @pyqtSlot()
    def run(self) -> None:
        try:
            result: ProjectStructureCreationResult = self._service.create(self._target_directory, self._template)
        except Exception as exc:  # Defensive bridge so worker exceptions do not crash Qt.
            self.failed.emit(str(exc))
            return
        self.finished.emit(result)
