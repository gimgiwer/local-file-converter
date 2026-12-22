"""Conversion, archiving, and PDF manipulation adapters around system tools."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

from file_converter.errors import ConverterError
from file_converter.storage import sanitize_filename

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:
    pass

ArchiveFormat = Literal["zip", "7z", "tar.zst", "tar.xz", "tar.lz4", "tar.gz", "tar.bz2", "tar"]
PdfCompressPreset = Literal["screen", "ebook", "printer"]

DOCUMENT_FORMATS = frozenset(
    {"docx", "doc", "odt", "rtf", "xlsx", "xls", "ods", "pptx", "ppt", "odp"}
)
WRITER_FORMATS = frozenset({"docx", "doc", "odt", "rtf"})
IMAGE_INPUT_FORMATS = frozenset(
    {"png", "jpeg", "webp", "avif", "heic", "bmp", "tiff", "gif", "ico"}
)
IMAGE_OUTPUT_FORMATS = frozenset({"png", "jpeg", "webp", "avif"})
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

_ALIASES = {"jpg": "jpeg", "tif": "tiff", "heif": "heic"}
_PIL_MAP = {
    "PNG": "png",
    "JPEG": "jpeg",
    "MPO": "jpeg",
    "WEBP": "webp",
    "AVIF": "avif",
    "HEIF": "heic",
    "HEIC": "heic",
    "BMP": "bmp",
    "TIFF": "tiff",
    "GIF": "gif",
    "ICO": "ico",
}
_OOXML_MARKERS = (
    ("word/document.xml", "docx"),
    ("ppt/presentation.xml", "pptx"),
    ("xl/workbook.xml", "xlsx"),
)
_ODF_MARKERS = (
    ("opendocument.text", "odt"),
    ("opendocument.spreadsheet", "ods"),
    ("opendocument.presentation", "odp"),
)
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "avif": "image/avif",
    "tar.zst": "application/zstd",
    "7z": "application/x-7z-compressed",
    "zip": "application/zip",
    "tar.xz": "application/x-xz",
    "tar.gz": "application/gzip",
    "tar.bz2": "application/x-bzip2",
    "tar.lz4": "application/x-lz4",
    "tar": "application/x-tar",
}
EXTENSIONS = {"pdf": ".pdf", "png": ".png", "jpeg": ".jpg", "webp": ".webp", "avif": ".avif"}
_TOOLS = ("soffice", "gs", "tar", "zstd", "7z", "xz", "gzip", "bzip2", "lz4")
_TAR_SPECS: dict[str, tuple[list[str], tuple[str, ...]]] = {
    "tar.zst": (["--zstd"], ("tar", "zstd")),
    "tar.xz": (["-J"], ("tar", "xz")),
    "tar.gz": (["-z"], ("tar", "gzip")),
    "tar.bz2": (["-j"], ("tar", "bzip2")),
    "tar.lz4": (["-I", "lz4"], ("tar", "lz4")),
    "tar": ([], ("tar",)),
}

# Balanced Writer PDF export filter reused from the local Nautilus workflow.
_WRITER_PDF_FILTER = (
    'pdf:writer_pdf_Export:{"UseLosslessCompression":{"type":"boolean","value":"false"},'
    '"Quality":{"type":"integer","value":"90"},'
    '"ReduceImageResolution":{"type":"boolean","value":"true"},'
    '"MaxImageResolution":{"type":"integer","value":"300"},'
    '"ExportBookmarks":{"type":"boolean","value":"true"},'
    '"EmbedStandardFonts":{"type":"boolean","value":"true"}}'
)


def normalize_format(fmt: str) -> str:
    cleaned = fmt.strip().lower().lstrip(".")
    return _ALIASES.get(cleaned, cleaned)


def allowed_targets(source_format: str) -> tuple[str, ...]:
    if source_format in DOCUMENT_FORMATS:
        return ("pdf",)
    if source_format in IMAGE_INPUT_FORMATS:
        return tuple(sorted((IMAGE_OUTPUT_FORMATS | {"pdf"}) - {source_format}))
    return ()


def check_tools() -> dict[str, bool]:
    return {tool: shutil.which(tool) is not None for tool in _TOOLS}


def _run_cmd(
    cmd: list[str],
    *,
    required_tools: tuple[str, ...],
    missing_code: str,
    fail_code: str,
    timeout_code: str = "",
    timeout: int = 60,
    cwd: Path | None = None,
    params: dict[str, object] | None = None,
) -> None:
    if any(shutil.which(tool) is None for tool in required_tools):
        raise ConverterError(status_code=500, code=missing_code, params=params)
    try:
        res = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise ConverterError(
            status_code=504, code=timeout_code or fail_code, params={"timeout_seconds": timeout}
        ) from exc
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip() or "unknown error"
        raise ConverterError(
            status_code=500, code=fail_code, params={**(params or {}), "detail": err}
        )


def _check_pixels(img: Image.Image, filename: str, max_pixels: int) -> None:
    if img.size[0] * img.size[1] > max_pixels:
        raise ConverterError(
            status_code=413,
            code="image_too_large",
            params={"filename": filename, "max_pixels": max_pixels},
        )


def _flatten_rgb(img: Image.Image) -> Image.Image:
    if img.mode in {"RGBA", "LA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img if img.mode == "RGB" else img.convert("RGB")


def _prepare_image(
    path: Path, filename: str, max_dimension: int | None, max_image_pixels: int
) -> Image.Image:
    with Image.open(path) as raw:
        _check_pixels(raw, filename, max_image_pixels)
        if getattr(raw, "n_frames", 1) > 1:
            raw.seek(0)
        img = ImageOps.exif_transpose(raw.copy())
    if max_dimension is not None and max(img.size) > max_dimension:
        scale = max_dimension / max(img.size)
        img = img.resize(
            (max(1, round(img.size[0] * scale)), max(1, round(img.size[1] * scale))),
            Image.Resampling.LANCZOS,
        )
    return img


def detect_file_format(path: Path, filename: str, max_image_pixels: int = 40_000_000) -> str:
    """Detect format from actual file contents so renamed invalid files are rejected."""
    if not path.is_file() or path.stat().st_size == 0:
        raise ConverterError(status_code=400, code="empty_file", params={"filename": filename})

    try:
        with Image.open(path) as img:
            _check_pixels(img, filename, max_image_pixels)
            pil_raw = (img.format or "").upper()
            img.verify()
    except Image.DecompressionBombError as exc:
        raise ConverterError(
            status_code=413,
            code="image_too_large",
            params={"filename": filename, "max_pixels": max_image_pixels},
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError):
        pil_raw = ""

    if pil_fmt := _PIL_MAP.get(pil_raw):
        return pil_fmt

    with path.open("rb") as handle:
        header = handle.read(16)

    if header.startswith(b"%PDF-"):
        try:
            _ = len(PdfReader(str(path)).pages)
        except (PdfReadError, OSError, ValueError) as exc:
            raise ConverterError(
                status_code=415, code="pdf_corrupted", params={"filename": filename}
            ) from exc
        return "pdf"
    if header.startswith(b"{\\rtf"):
        return "rtf"
    if header.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        ext = Path(filename).suffix.lower().lstrip(".")
        return ext if ext in {"xls", "ppt", "doc"} else "doc"

    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                for marker, fmt in _OOXML_MARKERS:
                    if marker in names:
                        return fmt
                if "mimetype" in names:
                    mime = zf.read("mimetype").decode("ascii", errors="ignore").strip()
                    for marker, fmt in _ODF_MARKERS:
                        if marker in mime:
                            return fmt
        except (zipfile.BadZipFile, OSError):
            pass

    raise ConverterError(
        status_code=415,
        code="unsupported_format",
        params={"filename": filename},
        extra={
            "supported_documents": sorted(DOCUMENT_FORMATS),
            "supported_images": sorted(IMAGE_INPUT_FORMATS),
        },
    )


def _convert_document_to_pdf(
    input_path: Path, source_format: str, output_dir: Path, timeout_seconds: int
) -> Path:
    pdf_filter = _WRITER_PDF_FILTER if source_format in WRITER_FORMATS else "pdf"
    with tempfile.TemporaryDirectory(prefix="lo-profile-") as profile:
        cmd = [
            "soffice",
            "--headless",
            f"-env:UserInstallation={Path(profile).as_uri()}",
            "--convert-to",
            pdf_filter,
            "--outdir",
            str(output_dir),
            str(input_path),
        ]
        _run_cmd(
            cmd,
            required_tools=("soffice",),
            missing_code="soffice_missing",
            fail_code="soffice_failed",
            timeout_code="soffice_timeout",
            timeout=timeout_seconds,
        )
    expected = output_dir / f"{input_path.stem}.pdf"
    if expected.is_file():
        return expected
    candidates = sorted(output_dir.glob("*.pdf"))
    if not candidates:
        raise ConverterError(status_code=500, code="soffice_no_output")
    return candidates[0]


def _convert_image(
    input_path: Path,
    original_filename: str,
    target_format: str,
    output_path: Path,
    quality: int | None,
    max_dimension: int | None,
    max_image_pixels: int,
) -> Path:
    with _prepare_image(input_path, original_filename, max_dimension, max_image_pixels) as img:
        if target_format == "jpeg":
            _flatten_rgb(img).save(output_path, format="JPEG", quality=quality or 90, optimize=True)
        elif target_format in {"webp", "avif"}:
            if img.mode not in {"RGB", "RGBA"}:
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            extra = {"method": 4} if target_format == "webp" else {}
            default_q = 82 if target_format == "webp" else 75
            img.save(
                output_path, format=target_format.upper(), quality=quality or default_q, **extra
            )
        elif target_format == "png":
            if img.mode not in {"RGB", "RGBA", "L", "LA", "P"}:
                img = img.convert("RGBA")
            img.save(output_path, format="PNG", optimize=True)
        elif target_format == "pdf":
            _flatten_rgb(img).save(output_path, format="PDF", resolution=150.0)
        else:
            raise ConverterError(
                status_code=400,
                code="invalid_image_target",
                params={"target_format": target_format},
            )
    return output_path


def convert_file(
    input_path: Path,
    original_filename: str,
    target_format: str,
    output_dir: Path,
    quality: int | None = None,
    soffice_timeout: int = 60,
    max_dimension: int | None = None,
    max_image_pixels: int = 40_000_000,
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
    if source_format in DOCUMENT_FORMATS:
        produced = _convert_document_to_pdf(input_path, source_format, output_dir, soffice_timeout)
        if produced.resolve() != target_path.resolve():
            shutil.move(str(produced), str(target_path))
        return target_path, out_name, source_format, MEDIA_TYPES["pdf"]

    _convert_image(
        input_path,
        original_filename,
        normalized_target,
        target_path,
        quality,
        max_dimension,
        max_image_pixels,
    )
    return target_path, out_name, source_format, MEDIA_TYPES[normalized_target]


def images_to_pdf(
    input_paths: list[tuple[Path, str]],
    output_path: Path,
    max_dimension: int | None = None,
    max_image_pixels: int = 40_000_000,
) -> int:
    """Combine 1+ validated images into a multi-page PDF and return page count."""
    pages: list[Image.Image] = []
    try:
        for path, name in input_paths:
            with _prepare_image(path, name, max_dimension, max_image_pixels) as img:
                pages.append(_flatten_rgb(img).copy())
        pages[0].save(
            output_path, format="PDF", resolution=150.0, save_all=True, append_images=pages[1:]
        )
        return len(pages)
    finally:
        for page in pages:
            page.close()


def compress_pdf(
    input_path: Path,
    output_path: Path,
    preset: PdfCompressPreset = "ebook",
    timeout_seconds: int = 60,
) -> None:
    """Compress a PDF via Ghostscript using screen, ebook, or printer preset."""
    cmd = [
        "gs",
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
        if not start_s.isdigit() or not end_s.isdigit():
            raise _bad()
        start, end = int(start_s), int(end_s)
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
    except (PdfReadError, OSError, ValueError) as exc:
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
        except (PdfReadError, OSError, ValueError) as exc:
            raise ConverterError(
                status_code=415, code="pdf_corrupted", params={"filename": path.name}
            ) from exc
    with output_path.open("wb") as handle:
        writer.write(handle)
    return total_pages
