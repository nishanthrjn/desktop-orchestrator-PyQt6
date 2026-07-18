"""Atomic, verified PNG persistence for rendered PDF pages."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from app.domain.errors import PdfExportError
from app.domain.pdf_export_models import RenderedPage


class AtomicPngWriter:
    """Write through a same-directory temporary file before final placement."""

    def write_png(self, rendered_page: RenderedPage, destination: Path, *, overwrite: bool) -> int:
        try:
            from PIL import Image
        except ImportError as exc:
            raise PdfExportError(
                "Pillow is not installed. Install the project dependencies and try again."
            ) from exc

        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.stem}-",
            suffix=".png.tmp",
            dir=destination.parent,
        )
        os.close(file_descriptor)
        temporary_path = Path(temporary_name)

        try:
            bitmap = rendered_page.payload
            if not hasattr(bitmap, "to_pil"):
                raise PdfExportError("The PDF renderer returned an unsupported bitmap.")
            image = bitmap.to_pil()
            try:
                image.save(temporary_path, format="PNG")
            finally:
                image.close()

            self._verify_png(temporary_path, Image)
            if overwrite:
                os.replace(temporary_path, destination)
            else:
                # Windows os.rename is atomic and fails when destination exists.
                os.rename(temporary_path, destination)
            self._verify_png(destination, Image)
            return destination.stat().st_size
        except FileExistsError:
            raise
        except OSError:
            raise
        except PdfExportError:
            raise
        except Exception as exc:
            raise PdfExportError(f"PNG encoding failed for {destination.name}: {exc}") from exc
        finally:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _verify_png(path: Path, image_type: object) -> None:
        if not path.exists() or path.stat().st_size <= 0:
            raise PdfExportError(f"PNG output was not created or is empty: {path.name}")
        try:
            with image_type.open(path) as image:  # type: ignore[attr-defined]
                if image.format != "PNG":
                    raise PdfExportError(f"Output is not a PNG image: {path.name}")
                image.verify()
        except PdfExportError:
            raise
        except Exception as exc:
            raise PdfExportError(f"PNG verification failed for {path.name}: {exc}") from exc
