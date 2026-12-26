"""Conversion, archiving, and PDF manipulation adapters around system tools."""

from __future__ import annotations

import logging
import math
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Literal

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError

from file_converter import documents, images, media
from file_converter.documents import DOCUMENT_FORMATS
from file_converter.errors import ConverterError
from file_converter.images import IMAGE_INPUT_FORMATS, IMAGE_OUTPUT_FORMATS
from file_converter.images import images_to_pdf as images_to_pdf
from file_converter.media import (
    AUDIO_INPUT_FORMATS,
    AUDIO_OUTPUT_FORMATS,
    VIDEO_INPUT_FORMATS,
    VIDEO_OUTPUT_FORMATS,
)
from file_converter.storage import sanitize_filename

ArchiveFormat = Literal["zip", "7z", "tar.zst", "tar.xz", "tar.lz4", "tar.gz", "tar.bz2", "tar"]
PdfCompressPreset = Literal["screen", "ebook", "printer"]

PDF_IMAGE_OUTPUT_FORMATS = frozenset({"png", "jpeg", "webp", "avif"})
MAX_PDF_RENDER_PAGES = 100
_logger = logging.getLogger(__name__)
MEDIA_INPUT_FORMATS = AUDIO_INPUT_FORMATS | VIDEO_INPUT_FORMATS
MEDIA_OUTPUT_FORMATS = AUDIO_OUTPUT_FORMATS | VIDEO_OUTPUT_FORMATS
PDF_COMPRESS_PRESETS: tuple[PdfCompressPreset, ...] = ("screen", "ebook", "printer")
ARCHIVE_FORMATS: tuple[ArchiveFormat, ...] = (
    "zip",
    "7z",
    "tar.zst",
    "tar.xz",
    "tar.lz4",
    "tar.gz",
    "tar.bz2",
    "tar",
)

FORMAT_ALIASES = {**media.ALIASES, **images.ALIASES, "markdown": "md"}
MEDIA_TYPES = {
    **documents.DOCUMENT_TYPES,
    **media.MEDIA_TYPES,
    **images.MEDIA_TYPES,
    "tar.zst": "application/zstd",
    "7z": "application/x-7z-compressed",
    "zip": "application/zip",
    "tar.xz": "application/x-xz",
    "tar.gz": "application/gzip",
    "tar.bz2": "application/x-bzip2",
    "tar.lz4": "application/x-lz4",
    "tar": "application/x-tar",
}
EXTENSIONS = {
    **{fmt: f".{fmt}" for fmt in DOCUMENT_FORMATS | IMAGE_OUTPUT_FORMATS | MEDIA_OUTPUT_FORMATS},
    "pdf": ".pdf",
    "jpeg": ".jpg",
    "alac": ".m4a",
}
_TOOLS = (
    "soffice",
    "pandoc",
    "gs",
    "pdftoppm",
    "ffmpeg",
    "ffprobe",
    "tar",
    "zstd",
    "7z",
    "xz",
    "gzip",
    "bzip2",
    "lz4",
)
_TAR_SPECS: dict[str, tuple[list[str], tuple[str, ...]]] = {
    "tar.zst": (["--zstd"], ("tar", "zstd")),
    "tar.xz": (["-J"], ("tar", "xz")),
    "tar.gz": (["-z"], ("tar", "gzip")),
    "tar.bz2": (["-j"], ("tar", "bzip2")),
    "tar.lz4": (["-I", "lz4"], ("tar", "lz4")),
    "tar": ([], ("tar",)),
}


def normalize_format(fmt: str) -> str:
    cleaned = fmt.strip().lower().lstrip(".")
    return FORMAT_ALIASES.get(cleaned, cleaned)


def allowed_targets(source_format: str) -> tuple[str, ...]:
    if source_format in DOCUMENT_FORMATS:
        return tuple(sorted(documents.document_targets(source_format)))
    if source_format in IMAGE_INPUT_FORMATS:
        return tuple(sorted((IMAGE_OUTPUT_FORMATS | {"pdf"}) - {source_format}))
    return tuple(sorted(media.allowed_targets(source_format)))


def check_tools() -> dict[str, bool]:
    return {tool: shutil.which(tool) is not None for tool in _TOOLS}


def _run_cmd(
    cmd: list[str],
    *,
    required_tools: tuple[str, ...],
    missing_code: str,
    fail_code: str,
    timeout_code: str = "",
    timeout: float = 60,
    cwd: Path | None = None,
    params: dict[str, object] | None = None,
) -> None:
    if any(shutil.which(tool) is None for tool in required_tools):
        raise ConverterError(status_code=503, code=missing_code, params=params)
    try:
        res = subprocess.run(
            cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ConverterError(status_code=503, code=missing_code, params=params) from exc
    except subprocess.TimeoutExpired as exc:
        raise ConverterError(
            status_code=504,
            code=timeout_code or fail_code,
            params={"timeout_seconds": max(1, round(timeout))},
        ) from exc
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        _logger.warning("%s failed (exit code %d): %s", cmd[0], res.returncode, err or "no output")
        detail = f"exit code {res.returncode}"
        if params and "detail" in params:
            detail = f"{params['detail']} ({detail})"
        raise ConverterError(
            status_code=500, code=fail_code, params={**(params or {}), "detail": detail}
        )


def detect_file_format(path: Path, filename: str, max_image_pixels: int = 40_000_000) -> str:
    """Detect format from actual file contents so renamed invalid files are rejected."""
    if not path.is_file() or path.stat().st_size == 0:
        raise ConverterError(status_code=400, code="empty_file", params={"filename": filename})

    if image := images.detect_image(path, filename, max_image_pixels):
        return image

    with path.open("rb") as handle:
        header = handle.read(16)

    if header.startswith(b"%PDF-"):
        try:
            if not len(PdfReader(str(path)).pages):
                raise ValueError("PDF has no pages")
        except (PyPdfError, OSError, ValueError) as exc:
            raise ConverterError(
                status_code=415, code="pdf_corrupted", params={"filename": filename}
            ) from exc
        return "pdf"
    if document := documents.detect_document(path, filename):
        return document
    if media_format := media.probe_media(path, filename):
        return media_format

    raise ConverterError(
        status_code=415,
        code="unsupported_format",
        params={"filename": filename},
        extra={
            "supported_documents": sorted(DOCUMENT_FORMATS),
            "supported_images": sorted(IMAGE_INPUT_FORMATS),
            "supported_audio": sorted(AUDIO_INPUT_FORMATS),
            "supported_video": sorted(VIDEO_INPUT_FORMATS),
        },
    )


def convert_file(
    input_path: Path,
    original_filename: str,
    target_format: str,
    output_dir: Path,
    quality: int | None = None,
    soffice_timeout: int = 60,
    max_dimension: int | None = None,
    max_image_pixels: int = 40_000_000,
    *,
    stream_copy: bool = False,
    video_codec: str = "auto",
    audio_bitrate: int | None = None,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    audio_channels: int | None = None,
    sample_rate: int | None = None,
    lossless: bool = False,
) -> tuple[Path, str, str, str]:
    """Convert one file and return (output_path, output_filename, source_format, media_type)."""
    source_format = detect_file_format(input_path, original_filename, max_image_pixels)
    normalized_target = normalize_format(target_format)
    targets = allowed_targets(source_format)
    if normalized_target not in targets:
        raise ConverterError(
            status_code=400,
            code="invalid_conversion",
            params={
                "source_format": source_format.upper(),
                "target_format": normalized_target.upper(),
                "allowed_targets": ", ".join(targets) if targets else "none",
            },
            extra={"source_format": source_format, "allowed_targets": list(targets)},
        )

    stem = sanitize_filename(Path(original_filename).stem, "converted")
    out_name = f"{stem}{EXTENSIONS[normalized_target]}"
    target_path = output_dir / out_name
    if source_format not in MEDIA_INPUT_FORMATS and (
        stream_copy
        or video_codec != "auto"
        or any(
            x is not None
            for x in (audio_bitrate, start_seconds, end_seconds, audio_channels, sample_rate)
        )
    ):
        raise ConverterError(400, "invalid_options")
    if lossless and not (
        (source_format in DOCUMENT_FORMATS and normalized_target == "pdf")
        or (source_format in IMAGE_INPUT_FORMATS and normalized_target == "webp")
    ):
        raise ConverterError(400, "invalid_options")

    if source_format in DOCUMENT_FORMATS:
        if quality is not None or max_dimension is not None:
            raise ConverterError(400, "invalid_options")
        documents.convert_document(
            input_path,
            source_format,
            normalized_target,
            target_path,
            soffice_timeout,
            lossless=lossless,
        )
    elif source_format in MEDIA_INPUT_FORMATS:
        media.convert_media(
            input_path,
            source_format,
            normalized_target,
            target_path,
            quality=quality,
            max_dimension=max_dimension,
            stream_copy=stream_copy,
            video_codec=video_codec,
            audio_bitrate=audio_bitrate,
            start_seconds=start_seconds,
            end_seconds=end_seconds,
            audio_channels=audio_channels,
            sample_rate=sample_rate,
        )
    else:
        images.convert_image(
            input_path,
            original_filename,
            normalized_target,
            target_path,
            quality,
            max_dimension,
            max_image_pixels,
            lossless=lossless,
        )
    return target_path, out_name, source_format, MEDIA_TYPES[normalized_target]


def compress_pdf(
    input_path: Path,
    output_path: Path,
    preset: PdfCompressPreset = "ebook",
    timeout_seconds: int = 60,
) -> None:
    """Compress a PDF via Ghostscript using screen, ebook, or printer preset."""
    cmd = [
        "gs",
        "-dSAFER",
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.5",
        f"-dPDFSETTINGS=/{preset}",
        "-dNOPAUSE",
        "-dQUIET",
        "-dBATCH",
        f"-sOutputFile={output_path}",
        str(input_path),
    ]
    _run_cmd(
        cmd,
        required_tools=("gs",),
        missing_code="gs_missing",
        fail_code="gs_failed",
        timeout_code="gs_timeout",
        timeout=timeout_seconds,
    )
    if not output_path.is_file():
        raise ConverterError(
            status_code=500, code="gs_failed", params={"detail": "no output created"}
        )


def parse_page_ranges(spec: str, total_pages: int) -> list[int]:
    """Parse 1-based inclusive page specs like '1,3-5' into deduplicated 0-based indices."""

    def _bad() -> ConverterError:
        return ConverterError(
            status_code=400,
            code="invalid_page_range",
            params={"pages": spec, "total_pages": total_pages},
        )

    cleaned = spec.strip()
    if not cleaned:
        raise _bad()
    indices: list[int] = []
    seen: set[int] = set()
    for token in cleaned.split(","):
        part = token.strip()
        start_s, sep, end_s = part.partition("-")
        start_s = start_s.strip()
        end_s = end_s.strip() if sep else start_s
        if not start_s.isdecimal() or not end_s.isdecimal():
            raise _bad()
        try:
            start, end = int(start_s), int(end_s)
        except ValueError as exc:
            raise _bad() from exc
        if start < 1 or end > total_pages or start > end:
            raise _bad()
        for idx in range(start - 1, end):
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)
    return indices


def split_pdf(
    input_path: Path, original_filename: str, pages_spec: str | None, output_dir: Path
) -> tuple[list[Path], int]:
    """Extract a page range to one PDF, or split every page into separate PDFs."""
    try:
        reader = PdfReader(str(input_path))
        total_pages = len(reader.pages)
    except (PyPdfError, OSError, ValueError) as exc:
        raise ConverterError(
            status_code=415, code="pdf_corrupted", params={"filename": original_filename}
        ) from exc

    stem = sanitize_filename(Path(original_filename).stem, "document")
    if pages_spec and pages_spec.strip():
        writer = PdfWriter()
        for idx in parse_page_ranges(pages_spec, total_pages):
            writer.add_page(reader.pages[idx])
        out_path = output_dir / f"{stem}_pages.pdf"
        with out_path.open("wb") as handle:
            writer.write(handle)
        return [out_path], total_pages

    produced: list[Path] = []
    width = max(3, len(str(total_pages)))
    for idx, page in enumerate(reader.pages, start=1):
        writer = PdfWriter()
        writer.add_page(page)
        out_path = output_dir / f"{stem}_page_{idx:0{width}d}.pdf"
        with out_path.open("wb") as handle:
            writer.write(handle)
        produced.append(out_path)
    return produced, total_pages


def pdf_to_images(
    input_path: Path,
    original_filename: str,
    pages_spec: str | None,
    output_dir: Path,
    target_format: str,
    quality: int = 85,
    max_dimension: int | None = None,
    dpi: int = 150,
    max_image_pixels: int = 40_000_000,
    timeout: int = 120,
) -> tuple[list[Path], int]:
    """Render selected PDF pages to image files with Ghostscript and Pillow."""
    normalized_target = normalize_format(target_format)
    if normalized_target not in PDF_IMAGE_OUTPUT_FORMATS:
        raise ConverterError(
            status_code=400,
            code="invalid_pdf_image_target",
            params={"target_format": normalized_target.upper()},
        )
    try:
        reader = PdfReader(str(input_path))
        total_pages = len(reader.pages)
    except (PyPdfError, OSError, ValueError) as exc:
        raise ConverterError(
            status_code=415, code="pdf_corrupted", params={"filename": original_filename}
        ) from exc
    indices = (
        parse_page_ranges(pages_spec, total_pages)
        if pages_spec and pages_spec.strip()
        else list(range(total_pages))
    )
    if len(indices) > MAX_PDF_RENDER_PAGES:
        raise ConverterError(
            status_code=400,
            code="pdf_too_many_pages",
            params={"max_pages": MAX_PDF_RENDER_PAGES, "page_count": len(indices)},
        )
    for idx in indices:
        try:
            page = reader.pages[idx]
            box = page.mediabox
            user_unit = float(page.user_unit)
            if user_unit <= 0 or not math.isfinite(user_unit):
                user_unit = 1.0
            width_px_f = abs(float(box.width)) * user_unit * dpi / 72
            height_px_f = abs(float(box.height)) * user_unit * dpi / 72
            if not math.isfinite(width_px_f) or not math.isfinite(height_px_f):
                raise ConverterError(
                    status_code=413,
                    code="image_too_large",
                    params={"filename": original_filename, "max_pixels": max_image_pixels},
                )
            width_px = math.ceil(width_px_f)
            height_px = math.ceil(height_px_f)
        except (PyPdfError, OSError, ValueError, TypeError, OverflowError) as exc:
            raise ConverterError(
                status_code=415, code="pdf_corrupted", params={"filename": original_filename}
            ) from exc
        if width_px * height_px > max_image_pixels:
            raise ConverterError(
                status_code=413,
                code="image_too_large",
                params={"filename": original_filename, "max_pixels": max_image_pixels},
            )

    stem = sanitize_filename(Path(original_filename).stem, "document")
    extension = EXTENSIONS[normalized_target].lstrip(".")
    outputs: list[Path] = []
    width = max(3, len(str(total_pages)))
    deadline = time.monotonic() + timeout
    for idx in indices:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConverterError(
                status_code=504,
                code="gs_timeout",
                params={"timeout_seconds": timeout},
            )
        png_path = output_dir / f".{stem}_page_{idx + 1:0{width}d}.render.png"
        cmd = [
            "gs",
            "-dSAFER",
            "-sDEVICE=png16m",
            f"-r{dpi}",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            f"-dFirstPage={idx + 1}",
            f"-dLastPage={idx + 1}",
            f"-sOutputFile={png_path}",
            str(input_path),
        ]
        try:
            _run_cmd(
                cmd,
                required_tools=("gs",),
                missing_code="gs_missing",
                fail_code="pdf_render_failed",
                timeout_code="gs_timeout",
                timeout=remaining,
                params={"detail": f"page {idx + 1}"},
            )
        except ConverterError as exc:
            if exc.code == "gs_timeout":
                raise ConverterError(
                    status_code=504,
                    code="gs_timeout",
                    params={"timeout_seconds": timeout},
                ) from exc
            raise
        if not png_path.is_file():
            raise ConverterError(
                status_code=500,
                code="pdf_render_failed",
                params={"detail": f"page {idx + 1} (no output created)"},
            )
        output_path = output_dir / f"{stem}_page_{idx + 1:0{width}d}.{extension}"
        try:
            with Image.open(png_path) as rendered:
                if rendered.width * rendered.height > max_image_pixels:
                    raise ConverterError(
                        status_code=413,
                        code="image_too_large",
                        params={"filename": original_filename, "max_pixels": max_image_pixels},
                    )
                image: Image.Image = rendered
                if max_dimension is not None and max(image.size) > max_dimension:
                    scale = max_dimension / max(image.size)
                    image = image.resize(
                        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                        Image.Resampling.LANCZOS,
                    )
                if normalized_target == "jpeg":
                    image.convert("RGB").save(
                        output_path,
                        format="JPEG",
                        quality=quality,
                        subsampling=0,
                        optimize=True,
                    )
                elif normalized_target == "png":
                    image.save(output_path, format="PNG", optimize=True)
                else:
                    image.save(
                        output_path,
                        format=normalized_target.upper(),
                        quality=quality,
                    )
        except Image.DecompressionBombError as exc:
            raise ConverterError(
                status_code=413,
                code="image_too_large",
                params={"filename": original_filename, "max_pixels": max_image_pixels},
            ) from exc
        except (OSError, ValueError) as exc:
            raise ConverterError(
                status_code=422,
                code="image_encode_failed",
                params={"target_format": normalized_target},
            ) from exc
        finally:
            png_path.unlink(missing_ok=True)
        outputs.append(output_path)
    return outputs, total_pages


def create_archive(
    source_dir: Path,
    archive_format: ArchiveFormat,
    output_dir: Path,
    archive_stem: str = "converted_batch",
) -> tuple[Path, str]:
    """Pack converted files into one of the supported archive formats."""
    safe_stem = sanitize_filename(archive_stem, "converted_batch")
    archive_path = output_dir / f"{safe_stem}.{archive_format}"
    if archive_format == "zip":
        with zipfile.ZipFile(
            archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as zf:
            for item in sorted(source_dir.iterdir()):
                if item.is_file():
                    zf.write(item, arcname=item.name)
        return archive_path, MEDIA_TYPES[archive_format]

    if archive_format == "7z":
        cmd = ["7z", "a", "-t7z", "-mx=5", "-bso0", "-bsp0", str(archive_path), "."]
        tools: tuple[str, ...] = ("7z",)
        cwd: Path | None = source_dir
    else:
        flags, tools = _TAR_SPECS[archive_format]
        cmd = ["tar", *flags, "-cf", str(archive_path), "-C", str(source_dir), "."]
        cwd = None

    _run_cmd(
        cmd,
        required_tools=tools,
        missing_code="archive_tool_missing",
        fail_code="archive_failed",
        cwd=cwd,
        params={"archive_format": archive_format, "tools": ", ".join(tools)},
    )
    return archive_path, MEDIA_TYPES[archive_format]


def merge_pdfs(input_paths: list[Path], output_path: Path) -> int:
    """Validate and merge 2+ PDF files into output_path, returning total page count."""
    if len(input_paths) < 2:
        raise ConverterError(status_code=400, code="merge_too_few")
    writer = PdfWriter()
    total_pages = 0
    for path in input_paths:
        try:
            reader = PdfReader(str(path))
            total_pages += len(reader.pages)
            writer.append(reader)
        except (PyPdfError, OSError, ValueError) as exc:
            raise ConverterError(
                status_code=415, code="pdf_corrupted", params={"filename": path.name}
            ) from exc
    with output_path.open("wb") as handle:
        writer.write(handle)
    return total_pages
