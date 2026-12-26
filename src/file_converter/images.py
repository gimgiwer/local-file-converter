"""Static raster conversion and lossless image-to-PDF export."""

from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from file_converter.errors import ConverterError

register_heif_opener()

# The keys are Pillow codec names. TGA has no signature, so try it last.
_CODECS = {
    "PNG": "png",
    "JPEG": "jpeg",
    "WEBP": "webp",
    "AVIF": "avif",
    "HEIF": "heic",
    "BMP": "bmp",
    "TIFF": "tiff",
    "GIF": "gif",
    "ICO": "ico",
    "JPEG2000": "jp2",
    "PPM": "ppm",
    "PCX": "pcx",
    "QOI": "qoi",
    "PSD": "psd",
    "TGA": "tga",
}
_ENCODERS = {fmt: name for name, fmt in _CODECS.items() if fmt != "psd"}
IMAGE_INPUT_FORMATS = frozenset(_CODECS.values())
IMAGE_OUTPUT_FORMATS = frozenset(_ENCODERS)
ALIASES = {"jpg": "jpeg", "tif": "tiff", "heif": "heic", "jpeg2000": "jp2", "pnm": "ppm"}
MEDIA_TYPES = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "avif": "image/avif",
    "heic": "image/heic",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "gif": "image/gif",
    "ico": "image/vnd.microsoft.icon",
    "jp2": "image/jp2",
    "ppm": "image/x-portable-pixmap",
    "pcx": "image/vnd.zbrush.pcx",
    "qoi": "image/qoi",
    "tga": "image/x-tga",
}
_QUALITY_DEFAULTS = {"jpeg": 90, "webp": 82, "avif": 75, "heic": 85}
_CODEC_ERRORS = (
    OSError,
    ValueError,
    SyntaxError,
    EOFError,
    IndexError,
    OverflowError,
    struct.error,
)


def _too_large(filename: str, max_pixels: int) -> ConverterError:
    return ConverterError(413, "image_too_large", {"filename": filename, "max_pixels": max_pixels})


def detect_image(path: Path, filename: str, max_pixels: int) -> str | None:
    try:
        with Image.open(path, formats=tuple(_CODECS)) as img:
            if img.width * img.height > max_pixels:
                raise _too_large(filename, max_pixels)
            fmt = "jpeg" if img.format == "MPO" else _CODECS.get(img.format or "")
            img.verify()
            return fmt
    except UnidentifiedImageError:
        return None
    except Image.DecompressionBombError as exc:
        raise _too_large(filename, max_pixels) from exc
    except _CODEC_ERRORS as exc:
        raise ConverterError(415, "image_corrupted", {"filename": filename}) from exc


def prepare_image(
    path: Path, filename: str, max_dimension: int | None, max_pixels: int, target: str
) -> Image.Image:
    try:
        with Image.open(path, formats=tuple(_CODECS)) as raw:
            if raw.width * raw.height > max_pixels:
                raise _too_large(filename, max_pixels)
            img = ImageOps.exif_transpose(raw)
        profile = img.info.get("icc_profile") if img.mode in {"RGB", "RGBA"} else None
        # Expand palette and colour-key alpha before interpolation.
        if img.has_transparency_data:
            if img.mode != "RGBA":
                img = img.convert("RGBA")
        elif img.mode.startswith("I;16"):
            if target in {"png", "tiff", "jp2"}:
                img = img.convert("I;16")
            else:
                img = img.convert("I").point(lambda x: x * (1 / 257)).convert("RGB")
        elif img.mode != "RGB":
            img = img.convert("RGB")
        img.info.clear()
        if profile and target in {"png", "jpeg", "webp", "heic", "avif", "tiff"}:
            img.info["icc_profile"] = profile
        if max_dimension:
            img.thumbnail(
                (max_dimension, max_dimension),
                Image.Resampling.LANCZOS,
                reducing_gap=None if img.mode == "I;16" else 2.0,
            )
        if img.mode == "RGBA" and target in {"jpeg", "bmp", "ppm", "pcx", "pdf"}:
            bg = Image.new("RGB", img.size, "white")
            bg.paste(img, mask=img.getchannel("A"))
            bg.info.update(img.info)
            return bg
        return img
    except Image.DecompressionBombError as exc:
        raise _too_large(filename, max_pixels) from exc
    except _CODEC_ERRORS as exc:
        raise ConverterError(415, "image_corrupted", {"filename": filename}) from exc


def _save_icon(img: Image.Image, dest: Path) -> None:
    img.thumbnail((256, 256), Image.Resampling.LANCZOS)
    side = max(img.size)
    square = Image.new("RGBA", (side, side))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256) if n < side]
    square.save(dest, format="ICO", sizes=[*sizes, square.size])


def _encode(img: Image.Image, dest: Path, target: str, quality: int | None, lossless: bool) -> None:
    if target == "ico":
        _save_icon(img, dest)
    elif target == "gif" and img.mode == "RGBA":
        # GIF reserves one palette entry for fully transparent pixels.
        palette = img.convert("RGB").quantize(colors=255)
        palette.paste(255, mask=img.getchannel("A").point(lambda a: 255 if a < 128 else 0))
        palette.save(dest, format="GIF", transparency=255, optimize=False)
    elif target == "webp" and lossless:
        img.save(dest, format="WEBP", lossless=True, exact=True, method=6)
    elif target in _QUALITY_DEFAULTS:
        options = {"subsampling": 0, "optimize": True} if target == "jpeg" else {}
        img.save(
            dest, format=_ENCODERS[target], quality=quality or _QUALITY_DEFAULTS[target], **options
        )
    elif target == "tiff":
        img.save(dest, format="TIFF", compression="tiff_adobe_deflate")
    else:
        img.save(dest, format=_ENCODERS[target], optimize=True)


def convert_image(
    path: Path,
    filename: str,
    target: str,
    dest: Path,
    quality: int | None,
    max_dimension: int | None,
    max_pixels: int,
    *,
    lossless: bool,
) -> None:
    if quality is not None and (target not in _QUALITY_DEFAULTS or lossless):
        raise ConverterError(400, "invalid_options")
    if target == "pdf":
        images_to_pdf([(path, filename)], dest, max_dimension, max_pixels)
        return
    with prepare_image(path, filename, max_dimension, max_pixels, target) as img:
        try:
            _encode(img, dest, target, quality, lossless)
        except _CODEC_ERRORS as exc:
            raise ConverterError(422, "image_encode_failed", {"target_format": target}) from exc


def _add_page(writer: PdfWriter, img: Image.Image) -> None:
    # Pillow's RGB PDF writer always recompresses to JPEG. Embed RGB pixels at 150 dpi.
    width, height = img.width * 72 / 150, img.height * 72 / 150
    page = writer.add_blank_page(width=width, height=height)
    pixels = DecodedStreamObject()
    pixels.set_data(img.tobytes())
    stream = pixels.flate_encode()
    stream.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(img.width),
            NameObject("/Height"): NumberObject(img.height),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
            NameObject("/BitsPerComponent"): NumberObject(8),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): writer._add_object(stream)})}
    )
    content = DecodedStreamObject()
    content.set_data(f"q {width:.2f} 0 0 {height:.2f} 0 0 cm /Im0 Do Q".encode("ascii"))
    page.replace_contents(content.flate_encode())


def images_to_pdf(
    input_paths: list[tuple[Path, str]],
    output_path: Path,
    max_dimension: int | None = None,
    max_image_pixels: int = 40_000_000,
) -> int:
    """Combine validated images, keeping only one uncompressed page in memory."""
    writer = PdfWriter()
    for path, name in input_paths:
        with prepare_image(path, name, max_dimension, max_image_pixels, "pdf") as img:
            _add_page(writer, img)
    writer.write(output_path)
    return len(input_paths)
