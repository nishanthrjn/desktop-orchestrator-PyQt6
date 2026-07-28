"""Atomic, cancellable vertical stitching for exported PDF page images."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from app.domain.enums import PdfExportOverwritePolicy, StitchingStatus
from app.domain.pdf_export_models import (
    ImageOutputFormat, PngCompressionOptions, StitchingOptions, StitchingResult,
)

_WEBP_MAX_DIMENSION = 16_383


class PageImageStitcher:
    """Create one verified lossless image from an ordered current-run page list."""

    def stitch_pages(
        self,
        page_image_paths: tuple[Path, ...],
        output_path: Path,
        options: StitchingOptions,
        overwrite_policy: PdfExportOverwritePolicy,
        compression: PngCompressionOptions | None = None,
        image_format: ImageOutputFormat = ImageOutputFormat.PNG,
        output_format: ImageOutputFormat | None = None,
        *,
        progress_callback: object | None = None,
        is_cancelled: object = lambda: False,
    ) -> StitchingResult:
        output_format = output_format or image_format
        if not options.enabled:
            return StitchingResult(False, StitchingStatus.NOT_REQUESTED)
        if is_cancelled():  # type: ignore[operator]
            return self._cancelled(options)
        if not page_image_paths:
            return self._failed(options, "No current-run page images were supplied.")
        output_path = Path(output_path)
        if output_path.exists() and overwrite_policy == PdfExportOverwritePolicy.SKIP:
            return StitchingResult(
                True, StitchingStatus.SKIPPED_EXISTING, output_path=output_path,
                page_spacing_px=options.page_spacing_px,
                normalized_page_widths=options.normalize_page_widths,
                warnings=("Existing stitched image was not overwritten.",),
            )
        if output_path.exists() and overwrite_policy not in {
            PdfExportOverwritePolicy.OVERWRITE,
        }:
            return self._failed(
                options, "The stitched output already exists and was not overwritten."
            )
        try:
            from PIL import Image
        except ImportError:
            return self._failed(options, "Pillow is not installed.")
        if output_path.suffix.lower() != output_format.extension:
            return self._failed(
                options,
                f"Stitched output extension does not match {output_format.value}.",
            )
        if output_format is ImageOutputFormat.WEBP_LOSSLESS:
            try:
                from PIL import features
                if not features.check("webp"):
                    return self._failed(options, "This Pillow installation does not support WebP.")
            except ImportError:
                return self._failed(options, "This Pillow installation does not support WebP.")

        dimensions: list[tuple[int, int]] = []
        try:
            for index, path in enumerate(page_image_paths, start=1):
                if is_cancelled():  # type: ignore[operator]
                    return self._cancelled(options)
                self._progress(progress_callback, f"Reading page image {index} of {len(page_image_paths)}",
                               index, len(page_image_paths))
                if not path.is_file() or path.stat().st_size <= 0:
                    return self._failed(options, f"Missing or empty page image: {path.name}")
                try:
                    with Image.open(path) as image:
                        if image.format != image_format.pillow_format:
                            return self._failed(
                                options,
                                f"Page image is not {image_format.value}: {path.name}",
                            )
                        image.verify()
                    with Image.open(path) as image:
                        dimensions.append((image.width, image.height))
                except Exception as exc:
                    return self._failed(
                        options, f"Could not validate page image {path.name}: {exc}"
                    )
            width, height, layout_dimensions, effective_spacing = _stitch_layout(
                tuple(dimensions), options.page_spacing_px, options.normalize_page_widths
            )
            original_width, original_height = width, height
            scale = 1.0
            warnings: list[str] = []
            if (
                output_format is ImageOutputFormat.WEBP_LOSSLESS
                and max(width, height) > _WEBP_MAX_DIMENSION
            ):
                try:
                    (
                        width, height, layout_dimensions,
                        effective_spacing, scale,
                    ) = _fit_layout_to_dimension_limit(
                        layout_dimensions, effective_spacing, _WEBP_MAX_DIMENSION
                    )
                except ValueError as exc:
                    return self._failed(options, str(exc))
                warnings.append(
                    "Stitched image was downscaled to "
                    f"{scale * 100:.1f}% ({original_width:,}x{original_height:,} to "
                    f"{width:,}x{height:,}) to fit WebP's "
                    f"{_WEBP_MAX_DIMENSION:,}-pixel dimension limit."
                )
            pixels = width * height
            memory = pixels * 3
            if pixels > options.max_pixel_threshold:
                return StitchingResult(
                    True, StitchingStatus.FAILED, width=width, height=height,
                    estimated_pixel_count=pixels, estimated_memory_bytes=memory,
                    page_spacing_px=options.page_spacing_px,
                    normalized_page_widths=options.normalize_page_widths,
                    error_message=(
                        f"Estimated stitched image size ({pixels:,} pixels) exceeds "
                        f"the safety limit ({options.max_pixel_threshold:,})."
                    ),
                )
            if pixels > options.warn_pixel_threshold:
                warnings.append(
                    f"Very large stitched image: {pixels:,} pixels, approximately "
                    f"{memory / (1024 ** 2):.1f} MiB uncompressed."
                )
            if is_cancelled():  # type: ignore[operator]
                return self._cancelled(
                    options, width, height, pixels, memory, warnings,
                    effective_spacing,
                )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{output_path.stem}-",
                suffix=f".tmp{output_format.extension}", dir=output_path.parent,
            )
            os.close(descriptor)
            temporary = Path(temporary_name)
            try:
                self._progress(progress_callback, "Creating stitched image", 0,
                               len(page_image_paths))
                canvas = Image.new("RGB", (width, height), options.background_rgb)
                try:
                    y = 0
                    for index, (path, (target_width, target_height)) in enumerate(
                        zip(page_image_paths, layout_dimensions, strict=True), start=1
                    ):
                        if is_cancelled():  # type: ignore[operator]
                            return self._cancelled(
                                options, width, height, pixels, memory, warnings,
                                effective_spacing,
                            )
                        with Image.open(path) as source:
                            source.load()
                            rgba = source.convert("RGBA")
                            try:
                                if rgba.size != (target_width, target_height):
                                    resized = rgba.resize(
                                        (target_width, target_height), Image.Resampling.LANCZOS
                                    )
                                    rgba.close()
                                    rgba = resized
                                x = (width - target_width) // 2
                                canvas.paste(rgba, (x, y), rgba)
                            finally:
                                rgba.close()
                            y += target_height
                            if index < len(page_image_paths):
                                y += effective_spacing
                        self._progress(
                            progress_callback,
                            f"Stitching page image {index} of {len(page_image_paths)}",
                            index, len(page_image_paths),
                        )
                    if is_cancelled():  # type: ignore[operator]
                        return self._cancelled(
                            options, width, height, pixels, memory, warnings,
                            effective_spacing,
                        )
                    compression = compression or PngCompressionOptions()
                    if output_format is ImageOutputFormat.PNG:
                        save_options = (
                            {"optimize": True, "compress_level": compression.compression_level}
                            if compression.enabled else {}
                        )
                    else:
                        save_options = {
                            "lossless": True, "quality": 100, "method": 6, "exact": True,
                        }
                    canvas.save(
                        temporary, format=output_format.pillow_format, **save_options
                    )
                finally:
                    canvas.close()
                if is_cancelled():  # type: ignore[operator]
                    return self._cancelled(
                        options, width, height, pixels, memory, warnings,
                        effective_spacing,
                    )
                # This file was just produced by this process and was already
                # bounded by our stricter explicit pixel/memory preflight. Pillow's
                # lower global decompression-bomb threshold would otherwise reject
                # valid large stitched outputs while reopening them for verification.
                previous_limit = Image.MAX_IMAGE_PIXELS
                try:
                    if previous_limit is not None:
                        Image.MAX_IMAGE_PIXELS = max(
                            previous_limit, options.max_pixel_threshold
                        )
                    with Image.open(temporary) as stitched:
                        if (
                            stitched.format != output_format.pillow_format
                            or stitched.size != (width, height)
                        ):
                            raise OSError("Stitched image verification failed.")
                        stitched.verify()
                finally:
                    Image.MAX_IMAGE_PIXELS = previous_limit
                if overwrite_policy == PdfExportOverwritePolicy.OVERWRITE:
                    os.replace(temporary, output_path)
                else:
                    os.rename(temporary, output_path)
                return StitchingResult(
                    True, StitchingStatus.SUCCESS, output_path=output_path,
                    width=width, height=height,
                    file_size_bytes=output_path.stat().st_size,
                    estimated_pixel_count=pixels, estimated_memory_bytes=memory,
                    page_spacing_px=effective_spacing,
                    normalized_page_widths=options.normalize_page_widths,
                    warnings=tuple(warnings),
                )
            finally:
                temporary.unlink(missing_ok=True)
        except MemoryError:
            return self._failed(options, "Insufficient memory for the stitched image.")
        except Exception as exc:
            return self._failed(options, str(exc) or exc.__class__.__name__)

    @staticmethod
    def _progress(callback: object | None, message: str, current: int, total: int) -> None:
        if callback is not None:
            callback(message, current, total)  # type: ignore[operator]

    @staticmethod
    def _failed(options: StitchingOptions, message: str) -> StitchingResult:
        return StitchingResult(
            True, StitchingStatus.FAILED,
            page_spacing_px=options.page_spacing_px,
            normalized_page_widths=options.normalize_page_widths,
            error_message=message,
        )

    @staticmethod
    def _cancelled(
        options: StitchingOptions, width: int = 0, height: int = 0,
        pixels: int = 0, memory: int = 0, warnings: list[str] | None = None,
        page_spacing_px: int | None = None,
    ) -> StitchingResult:
        return StitchingResult(
            True, StitchingStatus.CANCELLED, width=width, height=height,
            estimated_pixel_count=pixels, estimated_memory_bytes=memory,
            page_spacing_px=(
                options.page_spacing_px if page_spacing_px is None else page_spacing_px
            ),
            normalized_page_widths=options.normalize_page_widths,
            warnings=tuple(warnings or ()),
            error_message="Stitching was cancelled.",
        )


def estimate_stitched_size(
    dimensions: tuple[tuple[int, int], ...],
    spacing: int,
    normalize_widths: bool,
) -> tuple[int, int]:
    if not dimensions:
        raise ValueError("At least one page image is required.")
    if spacing < 0:
        raise ValueError("Spacing cannot be negative.")
    if any(width <= 0 or height <= 0 for width, height in dimensions):
        raise ValueError("Page dimensions must be positive.")
    width = max(item[0] for item in dimensions)
    height = sum(
        round(page_height * width / page_width) if normalize_widths else page_height
        for page_width, page_height in dimensions
    )
    return width, height + spacing * (len(dimensions) - 1)


def _stitch_layout(
    dimensions: tuple[tuple[int, int], ...], spacing: int, normalize_widths: bool,
) -> tuple[int, int, tuple[tuple[int, int], ...], int]:
    width, height = estimate_stitched_size(dimensions, spacing, normalize_widths)
    layout = tuple(
        (
            width,
            round(page_height * width / page_width),
        ) if normalize_widths else (page_width, page_height)
        for page_width, page_height in dimensions
    )
    return width, height, layout, spacing


def _fit_layout_to_dimension_limit(
    layout: tuple[tuple[int, int], ...], spacing: int, limit: int,
) -> tuple[int, int, tuple[tuple[int, int], ...], int, float]:
    """Find the largest uniformly scaled integer layout within a format limit."""
    if limit < 1:
        raise ValueError("Image dimension limit must be positive.")

    def scaled(scale: float) -> tuple[int, int, tuple[tuple[int, int], ...], int]:
        resized = tuple(
            (max(1, int(width * scale)), max(1, int(height * scale)))
            for width, height in layout
        )
        scaled_spacing = max(0, int(spacing * scale))
        width = max(item[0] for item in resized)
        height = sum(item[1] for item in resized) + scaled_spacing * (len(resized) - 1)
        return width, height, resized, scaled_spacing

    minimum = scaled(0.0)
    if max(minimum[0], minimum[1]) > limit:
        raise ValueError(
            f"The stitched image has too many pages to fit WebP's {limit:,}-pixel limit."
        )
    low, high = 0.0, 1.0
    best = minimum
    for _ in range(48):
        candidate_scale = (low + high) / 2
        candidate = scaled(candidate_scale)
        if max(candidate[0], candidate[1]) <= limit:
            low = candidate_scale
            best = candidate
        else:
            high = candidate_scale
    return best[0], best[1], best[2], best[3], low
