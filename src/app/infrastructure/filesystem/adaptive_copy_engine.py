"""Direct-copy engine selector for robocopy and Python parallel copy."""

from __future__ import annotations

import threading

from app.domain.enums import DirectCopyEngine
from app.domain.models import CopyJob, CopyResult
from app.domain.ports import CopyExecutionEngine, EventCallback


class AdaptiveCopyEngine(CopyExecutionEngine):
    """Delegate direct copy execution to the engine chosen in the copy profile."""

    def __init__(
        self,
        robocopy_engine: CopyExecutionEngine,
        parallel_engine: CopyExecutionEngine,
    ) -> None:
        self._robocopy_engine = robocopy_engine
        self._parallel_engine = parallel_engine
        self._lock = threading.Lock()
        self._active_engine: CopyExecutionEngine | None = None

    def execute(self, job: CopyJob, on_event: EventCallback) -> CopyResult:
        engine = (
            self._parallel_engine
            if job.request.profile.direct_copy_engine == DirectCopyEngine.PARALLEL_FOLDER_COPY
            else self._robocopy_engine
        )
        with self._lock:
            self._active_engine = engine
        try:
            return engine.execute(job, on_event)
        finally:
            with self._lock:
                self._active_engine = None

    def cancel(self) -> bool:
        with self._lock:
            engine = self._active_engine
        return engine.cancel() if engine is not None else False

    def is_running(self) -> bool:
        with self._lock:
            engine = self._active_engine
        return engine.is_running() if engine is not None else False
