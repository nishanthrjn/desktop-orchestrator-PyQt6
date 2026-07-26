"""Atomic, verified PNG persistence for rendered PDF pages."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from app.domain.errors import PdfExportError
from app.domain.pdf_export_models import (
    ImageOutputFormat, PngCompressionOptions, RenderedPage,
)


class AtomicPngWriter:
    """Atomically encode and verify PNG or lossless WebP page images."""

    def write_png(
        self, rendered_page: RenderedPage, destination: Path, *, overwrite: bool,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
    ) -> int:
        try:
            from PIL import Image
        except ImportError as exc:
            raise PdfExportError(
                "Pillow is not installed. Install the project dependencies and try again."
            ) from exc

        destination = Path(destination)
        if destination.suffix.lower() != image_format.extension:
            raise PdfExportError(
                f"Output extension does not match {image_format.value}: {destination.name}"
            )
        if image_format is ImageOutputFormat.WEBP_LOSSLESS:
            try:
                from PIL import features
                if not features.check("webp"):
                    raise PdfExportError("This Pillow installation does not support WebP.")
            except ImportError as exc:
                raise PdfExportError("This Pillow installation does not support WebP.") from exc
        destination.parent.mkdir(parents=True, exist_ok=True)
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.stem}-",
            suffix=f"{image_format.extension}.tmp",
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
                settings = compression or PngCompressionOptions()
                if image_format is ImageOutputFormat.PNG:
                    save_options = (
                        {"optimize": True, "compress_level": settings.compression_level}
                        if settings.enabled else {}
                    )
                else:
                    save_options = {
                        "lossless": True, "quality": 100, "method": 6, "exact": True,
                    }
                image.save(
                    temporary_path, format=image_format.pillow_format, **save_options
                )
            finally:
                image.close()

            self._verify_image(temporary_path, Image, image_format)
            if overwrite:
                os.replace(temporary_path, destination)
            else:
                # Windows os.rename is atomic and fails when destination exists.
                os.rename(temporary_path, destination)
            self._verify_image(destination, Image, image_format)
            return destination.stat().st_size
        except FileExistsError:
            raise
        except OSError:
            raise
        except PdfExportError:
            raise
        except Exception as exc:
            raise PdfExportError(
                f"{image_format.value} encoding failed for {destination.name}: {exc}"
            ) from exc
        finally:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _verify_image(
        path: Path, image_type: object, image_format: ImageOutputFormat,
    ) -> None:
        if not path.exists() or path.stat().st_size <= 0:
            raise PdfExportError(f"Image output was not created or is empty: {path.name}")
        try:
            with image_type.open(path) as image:  # type: ignore[attr-defined]
                if image.format != image_format.pillow_format:
                    raise PdfExportError(
                        f"Output is not {image_format.value}: {path.name}"
                    )
                image.verify()
        except PdfExportError:
            raise
        except Exception as exc:
            raise PdfExportError(f"Image verification failed for {path.name}: {exc}") from exc
