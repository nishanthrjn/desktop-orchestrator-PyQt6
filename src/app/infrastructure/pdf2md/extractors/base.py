"""Base extractor interface.

Concrete extractors implement ``extract()`` and ``is_available()``.  The
application never imports a concrete extractor directly — it calls
``get_extractor(engine)`` to obtain one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.application.services.pdf2md_config import Pdf2MdConfig
from app.domain.pdf2md_models import ExtractionDocument


class BaseExtractor(Protocol):
    """Protocol that all PDF extractor implementations must satisfy."""

    @property
    def name(self) -> str:
        """Short identifier used in config (e.g. 'pymupdf', 'marker')."""
        ...

    def is_available(self) -> bool:
        """Return True if the required optional dependency is importable."""
        ...

    def extract(self, pdf_path: Path, config: Pdf2MdConfig) -> ExtractionDocument:
        """Extract content from `pdf_path` and return a structured document."""
        ...


def get_extractor(engine: str) -> BaseExtractor:
    """Return a concrete extractor for the requested engine name.

    Imports are deferred so that missing optional packages don't crash startup.
    Raises ValueError for unknown engine names, RuntimeError if the requested
    engine's dependency is not installed.
    """
    if engine == "pymupdf":
        from app.infrastructure.pdf2md.extractors.pymupdf_extractor import PyMuPDFExtractor
        extractor: BaseExtractor = PyMuPDFExtractor()
    elif engine == "marker":
        from app.infrastructure.pdf2md.extractors.marker_extractor import MarkerExtractor
        extractor = MarkerExtractor()
    else:
        raise ValueError(f"Unknown extraction engine {engine!r}")

    if not extractor.is_available():
        raise RuntimeError(
            f"The '{engine}' extractor requires additional packages. "
            "Install them and retry, or choose a different engine."
        )
    return extractor
