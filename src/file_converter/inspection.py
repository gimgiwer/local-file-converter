"""Metadata and bounded local previews for the conversion queue."""

from __future__ import annotations

import base64
import subprocess
from io import BytesIO
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

from file_converter import converters, images, media
from file_converter.errors import ConverterError


def _png_url(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def _pdf_thumbnail(path: Path) -> str | None:
    # Bound the render before allocating a raster, including for large paper sizes.
    try:
        png = subprocess.check_output(
            ["pdftoppm", "-singlefile", "-scale-to", "360", "-png", path.resolve()],
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return _png_url(png) if png else None


def inspect_file(path: Path, filename: str, max_image_pixels: int) -> dict[str, object]:
    source = converters.detect_file_format(path, filename, max_image_pixels)
    if source == "pdf":
        with path.open("rb") as stream:
            pages = len(PdfReader(stream).pages)
        return {
            "kind": "pdf",
            "source_format": source,
            "targets": sorted(converters.PDF_IMAGE_OUTPUT_FORMATS),
            "pages": pages,
            "thumbnail": _pdf_thumbnail(path),
        }

    targets = list(converters.allowed_targets(source))
    result: dict[str, object] = {"source_format": source, "targets": targets}
    if source in images.IMAGE_INPUT_FORMATS:
        with images.prepare_image(path, filename, None, max_image_pixels, "png") as image:
            result.update(kind="image", width=image.width, height=image.height)
            image.thumbnail(
                (520, 360),
                Image.Resampling.LANCZOS,
                reducing_gap=None if image.mode == "I;16" else 2.0,
            )
            image.info.clear()
            buffer = BytesIO()
            image.save(buffer, "PNG")
            result["thumbnail"] = _png_url(buffer.getvalue())
    elif source in converters.MEDIA_INPUT_FORMATS:
        streams = media.inspect_media(path, filename)
        if not streams:
            raise ConverterError(415, "unsupported_format", {"filename": filename})
        result.update(streams)
        result["kind"] = "video" if streams["has_video"] else "audio"
        if not streams["has_audio"]:
            result["targets"] = sorted(set(targets) - media.AUDIO_OUTPUT_FORMATS)
        elif not streams["has_video"]:
            result["targets"] = sorted(set(targets) - media.VIDEO_OUTPUT_FORMATS)
    else:
        result["kind"] = "document"
    return result
