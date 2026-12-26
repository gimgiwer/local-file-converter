"""Local file conversion API and web interface."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import tempfile
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi_offline import FastAPIOffline
from pydantic import BaseModel, Field

from file_converter import media
from file_converter.config import Settings, load_settings
from file_converter.converters import (
    ARCHIVE_FORMATS,
    AUDIO_INPUT_FORMATS,
    AUDIO_OUTPUT_FORMATS,
    DOCUMENT_FORMATS,
    FORMAT_ALIASES,
    IMAGE_INPUT_FORMATS,
    IMAGE_OUTPUT_FORMATS,
    MEDIA_INPUT_FORMATS,
    MEDIA_TYPES,
    PDF_COMPRESS_PRESETS,
    PDF_IMAGE_OUTPUT_FORMATS,
    ArchiveFormat,
    PdfCompressPreset,
    allowed_targets,
    check_tools,
    compress_pdf,
    convert_file,
    create_archive,
    detect_file_format,
    images_to_pdf,
    merge_pdfs,
    normalize_format,
    pdf_to_images,
    split_pdf,
)
from file_converter.errors import ConverterError
from file_converter.i18n import Translator
from file_converter.inspection import inspect_file
from file_converter.storage import ArtifactMeta, ArtifactStore, sanitize_filename

_STATIC_DIR = Path(__file__).parent / "static"
_READ_CHUNK_SIZE = 1024 * 1024
_logger = logging.getLogger(__name__)
_OPENAPI_TAGS = [
    {"name": "convert", "description": "Single-file and batch conversions."},
    {"name": "pdf", "description": "PDF merge, compress, split, render, and images-to-PDF."},
    {"name": "files", "description": "Download, inspect metadata, or delete stored artifacts."},
    {"name": "system", "description": "Health, tool availability, formats, and i18n catalogs."},
]


@dataclass
class ConversionOptions:
    target_format: Annotated[
        str, Form(description="Target from /api/v1/formats, e.g. pdf, jpeg, opus, mp4")
    ]
    quality: Annotated[int | None, Form(ge=1, le=100)] = None
    stream_copy: Annotated[bool, Form(description="Keep compatible media streams unchanged")] = (
        False
    )
    video_codec: Annotated[str, Form(description="Codec from /api/v1/formats or auto")] = "auto"
    audio_bitrate: Annotated[
        int | None, Form(ge=8, le=1536, description="Audio bitrate in kbit/s")
    ] = None
    start_seconds: Annotated[float | None, Form(ge=0, le=2147483647)] = None
    end_seconds: Annotated[float | None, Form(gt=0, le=2147483647)] = None
    audio_channels: Annotated[int | None, Form(ge=1, le=2)] = None
    sample_rate: Annotated[int | None, Form(ge=8000, le=192000)] = None
    lossless: Annotated[
        bool, Form(description="Lossless WebP or full resolution images in document PDF exports")
    ] = False
    max_dimension: Annotated[int | None, Form(ge=64, le=16384)] = None


class ArtifactResponse(BaseModel):
    file_id: str = Field(description="32-character hexadecimal artifact identifier")
    filename: str
    media_type: str
    size_bytes: int
    source_format: str
    target_format: str
    download_url: str
    meta_url: str
    expires_at: str
    extra: dict[str, object] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: str
    detail: str
    locale: str


_COMMON_ERRORS: dict[int | str, dict[str, object]] = {
    400: {"model": ErrorResponse, "description": "Invalid request or incompatible conversion pair"},
    413: {"model": ErrorResponse, "description": "File size or image resolution exceeds limit"},
    415: {"model": ErrorResponse, "description": "Unsupported, spoofed, or corrupted file format"},
}
_FILE_ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ErrorResponse, "description": "Artifact not found or expired"},
}
_BINARY_CONTENT = {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}


def _to_response(meta: ArtifactMeta) -> ArtifactResponse:
    return ArtifactResponse(
        file_id=meta.file_id,
        filename=meta.filename,
        media_type=meta.media_type,
        size_bytes=meta.size_bytes,
        source_format=meta.source_format,
        target_format=meta.target_format,
        download_url=f"/api/v1/files/{meta.file_id}",
        meta_url=f"/api/v1/files/{meta.file_id}/meta",
        expires_at=meta.expires_at.isoformat(),
        extra=meta.extra,
    )


def _unique_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    parsed = Path(filename)
    counter = 1
    while candidate.exists():
        candidate = directory / f"{parsed.stem}_{counter}{parsed.suffix}"
        counter += 1
    return candidate


async def _save_upload(
    upload: UploadFile, dest_dir: Path, max_bytes: int, fallback: str = "upload"
) -> tuple[Path, str]:
    original_name = upload.filename or fallback
    if upload.size is not None and upload.size > max_bytes:
        raise ConverterError(
            413,
            "file_too_large",
            {"filename": original_name, "limit_mb": max_bytes // (1024 * 1024)},
        )
    dest_path = _unique_path(dest_dir, sanitize_filename(original_name, fallback=fallback))
    written = 0
    with dest_path.open("wb") as handle:
        while chunk := await upload.read(_READ_CHUNK_SIZE):
            written += len(chunk)
            if written > max_bytes:
                handle.close()
                dest_path.unlink(missing_ok=True)
                raise ConverterError(
                    status_code=413,
                    code="file_too_large",
                    params={"filename": original_name, "limit_mb": max_bytes // (1024 * 1024)},
                )
            handle.write(chunk)
    if written == 0:
        dest_path.unlink(missing_ok=True)
        raise ConverterError(status_code=400, code="empty_file", params={"filename": original_name})
    return dest_path, original_name


async def _cleanup_loop(store: ArtifactStore, interval_seconds: int) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await asyncio.to_thread(store.cleanup_expired)
        except Exception:
            _logger.exception("Artifact cleanup failed")


async def _workspace() -> AsyncGenerator[Path]:
    # FileResponse reads the output after the route has returned.
    with tempfile.TemporaryDirectory(prefix="conv-single-") as tmp:
        yield Path(tmp)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()
    store = ArtifactStore(cfg.storage_dir, ttl_seconds=cfg.file_ttl_seconds)
    translator = Translator()
    index_html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    semaphore = asyncio.Semaphore(cfg.max_concurrent_jobs)

    def _locale(req: Request) -> str:
        return translator.resolve_locale(
            req.query_params.get("lang"), req.headers.get("accept-language"), cfg.default_locale
        )

    async def _store_response(
        path: Path,
        filename: str,
        media_type: str,
        source_format: str,
        target_format: str,
        extra: dict[str, object] | None = None,
    ) -> ArtifactResponse:
        return _to_response(
            await asyncio.to_thread(
                store.save_file,
                path,
                filename,
                media_type,
                source_format,
                target_format,
                cfg.file_ttl_seconds,
                extra,
            )
        )

    async def _ingest(
        files: list[UploadFile],
        dest_dir: Path,
        *,
        min_count: int = 1,
        too_few_code: str = "batch_empty",
        too_many_code: str = "batch_too_many",
        expected: frozenset[str] | None = None,
        mismatch_code: str = "unsupported_format",
        fallback_prefix: str = "file",
    ) -> tuple[list[tuple[Path, str]], int]:
        if len(files) < min_count:
            raise ConverterError(status_code=400, code=too_few_code)
        if len(files) > cfg.max_batch_files:
            raise ConverterError(
                status_code=400, code=too_many_code, params={"max_files": cfg.max_batch_files}
            )
        items: list[tuple[Path, str]] = []
        total_bytes = 0
        for idx, upload in enumerate(files, start=1):
            path, name = await _save_upload(
                upload, dest_dir, cfg.max_file_size_bytes, fallback=f"{fallback_prefix}_{idx}"
            )
            total_bytes += path.stat().st_size
            if expected is not None:
                detected = await asyncio.to_thread(
                    detect_file_format, path, name, cfg.max_image_pixels
                )
                if detected not in expected:
                    raise ConverterError(
                        status_code=415,
                        code=mismatch_code,
                        params={"filename": name, "detected_format": detected.upper()},
                    )
            items.append((path, name))
        return items, total_bytes

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        store.cleanup_expired()
        task = asyncio.create_task(_cleanup_loop(store, cfg.cleanup_interval_seconds))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPIOffline(
        favicon_url="/static/favicon.svg",
        title="File Converter API",
        version="0.1.0",
        description=(
            "Convert documents, images, audio and video locally. "
            "See `GET /api/v1/formats` for compatible targets. "
            "Use `POST /api/v1/convert` to get a download link or request `direct=true`. "
            "PDF tools support merging, extracting pages, rendering and compression."
        ),
        openapi_tags=_OPENAPI_TAGS,
        docs_url="/docs",
        redoc_url="/redoc",
        swagger_ui_parameters={
            "validatorUrl": None,
            "displayRequestDuration": True,
            "tryItOutEnabled": True,
            "defaultModelsExpandDepth": 2,
        },
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @app.middleware("http")
    async def add_process_time_header(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.2f}"
        # ReDoc otherwise requests a remote logo even with its bundle installed locally.
        response.headers["Content-Security-Policy"] = (
            "img-src 'self' data: blob:; connect-src 'self'; font-src 'self' data:; "
            "object-src 'none'; base-uri 'none'"
        )
        return response

    @app.exception_handler(ConverterError)
    async def handle_converter_error(request: Request, exc: ConverterError) -> JSONResponse:
        locale = _locale(request)
        payload: dict[str, object] = {
            "error": exc.code,
            "detail": translator.translate(f"errors.{exc.code}", locale, **exc.params),
            "locale": locale,
            **exc.extra,
        }
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def index() -> HTMLResponse:
        return HTMLResponse(index_html)

    @app.get("/api/v1/health", tags=["system"])
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "tools": check_tools(),
            "file_ttl_seconds": cfg.file_ttl_seconds,
            "max_file_size_mb": cfg.max_file_size_bytes // (1024 * 1024),
            "max_batch_files": cfg.max_batch_files,
            "max_concurrent_jobs": cfg.max_concurrent_jobs,
            "max_image_pixels": cfg.max_image_pixels,
            "default_locale": cfg.default_locale,
            "available_locales": list(translator.available_locales),
        }

    @app.get("/api/v1/i18n", tags=["system"])
    async def i18n(request: Request) -> dict[str, object]:
        locale = _locale(request)
        return {
            "locale": locale,
            "available_locales": list(translator.available_locales),
            "locale_labels": translator.locale_labels(),
            "ui": translator.ui_strings(locale),
        }

    @app.get("/api/v1/formats", tags=["system"])
    def formats() -> dict[str, object]:
        all_inputs = sorted(DOCUMENT_FORMATS | IMAGE_INPUT_FORMATS | MEDIA_INPUT_FORMATS)
        conversions = {fmt: list(allowed_targets(fmt)) for fmt in all_inputs}
        return {
            "aliases": FORMAT_ALIASES,
            "documents": sorted(DOCUMENT_FORMATS),
            "image_inputs": sorted(IMAGE_INPUT_FORMATS),
            "image_outputs": sorted(IMAGE_OUTPUT_FORMATS),
            "pdf_image_outputs": sorted(PDF_IMAGE_OUTPUT_FORMATS),
            "sample_rates": media.available_sample_rates(),
            "max_batch_files": cfg.max_batch_files,
            "max_file_size_mb": cfg.max_file_size_bytes // (1024 * 1024),
            "audio_inputs": sorted(AUDIO_INPUT_FORMATS),
            "audio_outputs": conversions["wav"],
            "video_inputs": sorted(MEDIA_INPUT_FORMATS - AUDIO_INPUT_FORMATS),
            "video_outputs": sorted(set(conversions["mp4"]) - AUDIO_OUTPUT_FORMATS),
            "video_codecs": media.available_video_codecs(),
            "archive_formats": list(ARCHIVE_FORMATS),
            "pdf_compress_presets": list(PDF_COMPRESS_PRESETS),
            "conversions": conversions,
        }

    @app.post("/api/v1/inspect", tags=["convert"], responses=_COMMON_ERRORS)
    async def inspect_upload(
        work: Annotated[Path, Depends(_workspace)],
        file: Annotated[UploadFile, File(description="Source file")],
    ) -> dict[str, object]:
        """Identify a file and its export options without keeping a copy."""
        path, name = await _save_upload(file, work, cfg.max_file_size_bytes)
        async with semaphore:
            return await asyncio.to_thread(inspect_file, path, name, cfg.max_image_pixels)

    @app.post(
        "/api/v1/convert",
        response_model=ArtifactResponse,
        responses={
            **_COMMON_ERRORS,
            200: {
                "description": "Artifact metadata, or the converted file when direct=true.",
                "content": _BINARY_CONTENT,
            },
        },
        tags=["convert"],
    )
    async def convert_single(
        work: Annotated[Path, Depends(_workspace)],
        file: Annotated[UploadFile, File(description="Source document, image, audio or video")],
        options: Annotated[ConversionOptions, Depends()],
        direct: Annotated[bool, Form(description="Stream converted file without storing")] = False,
    ) -> ArtifactResponse | Response:
        input_dir, out_dir = work / "in", work / "out"
        input_dir.mkdir()
        out_dir.mkdir()
        input_path, original_name = await _save_upload(file, input_dir, cfg.max_file_size_bytes)
        orig_size = input_path.stat().st_size
        async with semaphore:
            out_path, out_name, src_fmt, media_type = await asyncio.to_thread(
                convert_file,
                input_path,
                original_name,
                output_dir=out_dir,
                soffice_timeout=cfg.soffice_timeout_seconds,
                max_image_pixels=cfg.max_image_pixels,
                **asdict(options),
            )
        if direct:
            return FileResponse(
                path=out_path,
                filename=out_name,
                media_type=media_type,
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "X-Original-Size-Bytes": str(orig_size),
                },
            )
        return await _store_response(
            out_path,
            out_name,
            media_type,
            src_fmt,
            normalize_format(options.target_format),
            {"original_size_bytes": orig_size},
        )

    @app.post(
        "/api/v1/convert/batch",
        response_model=ArtifactResponse,
        responses=_COMMON_ERRORS,
        tags=["convert"],
    )
    async def convert_batch(
        files: Annotated[list[UploadFile], File(description="Files to convert")],
        options: Annotated[ConversionOptions, Depends()],
        archive_format: Annotated[
            ArchiveFormat,
            Form(description="zip, 7z, tar.zst, tar.xz, tar.lz4, tar.gz, tar.bz2, or tar"),
        ] = "tar.zst",
    ) -> ArtifactResponse:
        with tempfile.TemporaryDirectory(prefix="conv-batch-") as tmp:
            work = Path(tmp)
            input_dir, stage_dir, archive_dir = work / "in", work / "stage", work / "archive"
            for d in (input_dir, stage_dir, archive_dir):
                d.mkdir()
            items, orig_total = await _ingest(files, input_dir)
            names: list[str] = []
            sources: set[str] = set()
            async with semaphore:
                for idx, (input_path, orig_name) in enumerate(items, start=1):
                    item_out = work / f"item_{idx}"
                    item_out.mkdir()
                    out_path, out_name, src_fmt, _ = await asyncio.to_thread(
                        convert_file,
                        input_path,
                        orig_name,
                        output_dir=item_out,
                        soffice_timeout=cfg.soffice_timeout_seconds,
                        max_image_pixels=cfg.max_image_pixels,
                        **asdict(options),
                    )
                    dest = _unique_path(stage_dir, out_name)
                    shutil.move(str(out_path), str(dest))
                    names.append(dest.name)
                    sources.add(src_fmt)
                archive_path, media_type = await asyncio.to_thread(
                    create_archive, stage_dir, archive_format, archive_dir
                )
            return await _store_response(
                archive_path,
                archive_path.name,
                media_type,
                f"batch:{','.join(sorted(sources))}",
                f"{normalize_format(options.target_format)}+{archive_format}",
                {
                    "archive_format": archive_format,
                    "file_count": len(names),
                    "files": names,
                    "original_size_bytes": orig_total,
                },
            )

    @app.post(
        "/api/v1/pdf/merge", response_model=ArtifactResponse, responses=_COMMON_ERRORS, tags=["pdf"]
    )
    async def pdf_merge(
        files: Annotated[list[UploadFile], File(description="Two or more PDF files")],
        output_name: Annotated[str, Form()] = "merged.pdf",
    ) -> ArtifactResponse:
        with tempfile.TemporaryDirectory(prefix="pdf-merge-") as tmp:
            work = Path(tmp)
            items, orig_total = await _ingest(
                files,
                work,
                min_count=2,
                too_few_code="merge_too_few",
                too_many_code="merge_too_many",
                expected=frozenset({"pdf"}),
                mismatch_code="merge_non_pdf",
                fallback_prefix="part",
            )
            final_name = f"{sanitize_filename(Path(output_name).stem, 'merged')}.pdf"
            merged_path = work / final_name
            async with semaphore:
                pages = await asyncio.to_thread(merge_pdfs, [p for p, _ in items], merged_path)
            return await _store_response(
                merged_path,
                final_name,
                MEDIA_TYPES["pdf"],
                "pdf",
                "pdf",
                {"input_count": len(items), "page_count": pages, "original_size_bytes": orig_total},
            )

    @app.post(
        "/api/v1/pdf/from-images",
        response_model=ArtifactResponse,
        responses=_COMMON_ERRORS,
        tags=["pdf"],
    )
    async def pdf_from_images(
        files: Annotated[list[UploadFile], File(description="Supported image files")],
        max_dimension: Annotated[int | None, Form(ge=64, le=16384)] = None,
        output_name: Annotated[str, Form()] = "images.pdf",
    ) -> ArtifactResponse:
        with tempfile.TemporaryDirectory(prefix="img-pdf-") as tmp:
            work = Path(tmp)
            items, orig_total = await _ingest(
                files,
                work,
                too_few_code="images_to_pdf_empty",
                too_many_code="images_to_pdf_too_many",
                expected=IMAGE_INPUT_FORMATS,
                mismatch_code="images_to_pdf_non_image",
                fallback_prefix="image",
            )
            final_name = f"{sanitize_filename(Path(output_name).stem, 'images')}.pdf"
            out_path = work / final_name
            async with semaphore:
                pages = await asyncio.to_thread(
                    images_to_pdf, items, out_path, max_dimension, cfg.max_image_pixels
                )
            return await _store_response(
                out_path,
                final_name,
                MEDIA_TYPES["pdf"],
                "images",
                "pdf",
                {"input_count": len(items), "page_count": pages, "original_size_bytes": orig_total},
            )

    @app.post(
        "/api/v1/pdf/to-images",
        response_model=ArtifactResponse,
        responses=_COMMON_ERRORS,
        tags=["pdf"],
    )
    async def pdf_to_images_endpoint(
        file: Annotated[UploadFile, File(description="PDF file")],
        target_format: Annotated[str, Form(description="png, jpeg, webp, or avif")],
        pages: Annotated[
            str | None, Form(description="Optional 1-based ranges (e.g. 1,3-5)")
        ] = None,
        quality: Annotated[int, Form(ge=1, le=100)] = 85,
        max_dimension: Annotated[int | None, Form(ge=64, le=16384)] = None,
        archive_format: Annotated[
            ArchiveFormat,
            Form(description="Archive format for multiple rendered pages"),
        ] = "zip",
    ) -> ArtifactResponse:
        normalized_target = normalize_format(target_format)
        if normalized_target not in PDF_IMAGE_OUTPUT_FORMATS:
            raise ConverterError(
                status_code=400,
                code="invalid_pdf_image_target",
                params={"target_format": normalized_target.upper()},
            )
        with tempfile.TemporaryDirectory(prefix="pdf-images-") as tmp:
            work = Path(tmp)
            input_dir, stage_dir, archive_dir = work / "in", work / "stage", work / "archive"
            for directory in (input_dir, stage_dir, archive_dir):
                directory.mkdir()
            items, orig_size = await _ingest(
                [file], input_dir, expected=frozenset({"pdf"}), mismatch_code="split_non_pdf"
            )
            input_path, orig_name = items[0]
            archive_path: Path | None = None
            media_type = ""
            async with semaphore:
                outputs, total_pages = await asyncio.to_thread(
                    pdf_to_images,
                    input_path,
                    orig_name,
                    pages,
                    stage_dir,
                    normalized_target,
                    quality,
                    max_dimension,
                    max_image_pixels=cfg.max_image_pixels,
                    timeout=cfg.soffice_timeout_seconds,
                )
                if len(outputs) > 1:
                    stem = sanitize_filename(Path(orig_name).stem, "pdf_pages")
                    archive_path, media_type = await asyncio.to_thread(
                        create_archive,
                        stage_dir,
                        archive_format,
                        archive_dir,
                        f"{stem}_{normalized_target}",
                    )
            if archive_path is None:
                return await _store_response(
                    outputs[0],
                    outputs[0].name,
                    MEDIA_TYPES[normalized_target],
                    "pdf",
                    normalized_target,
                    {
                        "source_pages": total_pages,
                        "pages": pages.strip() if pages else "all",
                        "original_size_bytes": orig_size,
                    },
                )
            return await _store_response(
                archive_path,
                archive_path.name,
                media_type,
                "pdf",
                f"{normalized_target}+{archive_format}",
                {
                    "archive_format": archive_format,
                    "source_pages": total_pages,
                    "file_count": len(outputs),
                    "format": normalized_target,
                    "original_size_bytes": orig_size,
                },
            )

    @app.post(
        "/api/v1/pdf/split", response_model=ArtifactResponse, responses=_COMMON_ERRORS, tags=["pdf"]
    )
    async def pdf_split(
        file: Annotated[UploadFile, File(description="PDF file to split")],
        pages: Annotated[
            str | None, Form(description="Optional 1-based ranges (e.g. 1,3-5)")
        ] = None,
        archive_format: Annotated[
            ArchiveFormat,
            Form(description="zip, 7z, tar.zst, tar.xz, tar.lz4, tar.gz, tar.bz2, or tar"),
        ] = "tar.zst",
    ) -> ArtifactResponse:
        with tempfile.TemporaryDirectory(prefix="pdf-split-") as tmp:
            work = Path(tmp)
            input_dir, stage_dir, archive_dir = work / "in", work / "stage", work / "archive"
            for d in (input_dir, stage_dir, archive_dir):
                d.mkdir()
            items, orig_size = await _ingest(
                [file], input_dir, expected=frozenset({"pdf"}), mismatch_code="split_non_pdf"
            )
            input_path, orig_name = items[0]
            archive_path: Path | None = None
            media_type = ""
            async with semaphore:
                outputs, total_pages = await asyncio.to_thread(
                    split_pdf, input_path, orig_name, pages, stage_dir
                )
                if len(outputs) > 1:
                    stem = sanitize_filename(Path(orig_name).stem, "split_pages")
                    archive_path, media_type = await asyncio.to_thread(
                        create_archive, stage_dir, archive_format, archive_dir, f"{stem}_pages"
                    )
            if archive_path is None:
                return await _store_response(
                    outputs[0],
                    outputs[0].name,
                    MEDIA_TYPES["pdf"],
                    "pdf",
                    "pdf",
                    {
                        "source_pages": total_pages,
                        "pages": pages.strip() if pages else "all",
                        "original_size_bytes": orig_size,
                    },
                )
            return await _store_response(
                archive_path,
                archive_path.name,
                media_type,
                "pdf",
                f"pdf+{archive_format}",
                {
                    "archive_format": archive_format,
                    "source_pages": total_pages,
                    "file_count": len(outputs),
                    "files": [p.name for p in outputs],
                    "original_size_bytes": orig_size,
                },
            )

    @app.post(
        "/api/v1/pdf/compress",
        response_model=ArtifactResponse,
        responses=_COMMON_ERRORS,
        tags=["pdf"],
    )
    async def pdf_compress(
        file: Annotated[UploadFile, File(description="PDF file to compress")],
        preset: Annotated[PdfCompressPreset, Form()] = "ebook",
    ) -> ArtifactResponse:
        with tempfile.TemporaryDirectory(prefix="pdf-compress-") as tmp:
            work = Path(tmp)
            items, orig_size = await _ingest(
                [file], work, expected=frozenset({"pdf"}), mismatch_code="compress_non_pdf"
            )
            input_path, orig_name = items[0]
            out_name = f"{sanitize_filename(Path(orig_name).stem, 'document')}_compressed.pdf"
            out_path = work / out_name
            async with semaphore:
                await asyncio.to_thread(
                    compress_pdf, input_path, out_path, preset, cfg.soffice_timeout_seconds
                )
            saved_pct = (
                round((1.0 - out_path.stat().st_size / orig_size) * 100.0, 1) if orig_size else 0.0
            )
            return await _store_response(
                out_path,
                out_name,
                MEDIA_TYPES["pdf"],
                "pdf",
                "pdf",
                {"preset": preset, "original_size_bytes": orig_size, "saved_percent": saved_pct},
            )

    @app.get(
        "/api/v1/files/{file_id}",
        response_class=FileResponse,
        responses={
            **_FILE_ERRORS,
            200: {"description": "File with its output media type.", "content": _BINARY_CONTENT},
        },
        tags=["files"],
    )
    async def download_file(file_id: str) -> FileResponse:
        file_path, meta = store.get_artifact(file_id)
        return FileResponse(
            path=file_path,
            media_type=meta.media_type,
            filename=meta.filename,
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.get(
        "/api/v1/files/{file_id}/meta",
        response_model=ArtifactResponse,
        responses=_FILE_ERRORS,
        tags=["files"],
    )
    async def file_meta(file_id: str) -> ArtifactResponse:
        _, meta = store.get_artifact(file_id)
        return _to_response(meta)

    @app.delete("/api/v1/files/{file_id}", status_code=204, responses=_FILE_ERRORS, tags=["files"])
    async def delete_file(file_id: str) -> Response:
        if not store.delete_artifact(file_id):
            raise ConverterError(status_code=404, code="file_not_found")
        return Response(status_code=204)

    return app


app = create_app()
