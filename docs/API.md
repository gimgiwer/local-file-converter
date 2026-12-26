# File Converter API Reference

[🇺🇸 English](API.md) | [🇷🇺 Русский](API-ru.md)

- **Swagger UI** — `/docs` (`displayRequestDuration`, `tryItOutEnabled`)
- **ReDoc** — `/redoc`
- **OpenAPI JSON schema** — `/openapi.json`

Every HTTP response includes `X-Process-Time-Ms`. File downloads also set `X-Content-Type-Options: nosniff`.

## Localization (i18n)

Error messages and web UI strings live in JSON files under `src/file_converter/locales/` (`en.json` and `ru.json`). The service picks a locale in this order:

1. query parameter `?lang=<code>` (for example, `?lang=ru`);
2. `Accept-Language` header parsed with `q` weights (tags with `q <= 0` are ignored);
3. environment variable `DEFAULT_LOCALE` (default: `en`);
4. fallback to `en`.

To add a language, add `src/file_converter/locales/<lang>.json` with `errors` and `ui` keys; no Python changes are required.

## Supported formats

The server inspects file content. Plain text and delimited files need a matching extension and valid UTF-8. Legacy Office formats share a container and use the extension to distinguish applications.

Each document group supports conversion within that group and export to PDF.

- **Text and books** — `docx`, `doc`, `odt`, `rtf`, `txt`, `md`, `rst`, `org`, `textile`, `epub`, `fb2`
- **Spreadsheets** — `xlsx`, `xls`, `ods`, `csv`, `tsv` (delimited output contains a single sheet)
- **Presentations** — `pptx`, `ppt`, `odp`
- **Audio outputs** — `opus`, `flac`, `mp3`, `wav`, `aac`, `m4a` (AAC), `alac` (M4A), `ogg` (Vorbis), `aiff`, `wv`, `wma`, `ac3`, `eac3`
- **Video outputs** — `mp4`, `mov`, `webm`, `mkv`, `avi`, `ts`, `gif` (video with sound can also be exported to an audio format)
- **Images** — `png`, `jpeg` (`jpg`), `webp`, `avif`, `heic` (`heif`), `bmp`, `tiff` (`tif`), `gif`, `ico`, `tga`, `qoi`, `jp2`, `ppm`, `pcx` (PSD is input only; only the first frame is converted; images can be exported to PDF)
- **Batch / split archives** — `zip`, `7z`, `tar.zst` (default), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, `tar`
- **PDF compression presets** — `screen` (72 dpi), `ebook` (150 dpi), `printer` (300 dpi)
- **PDF image outputs** — `png`, `jpeg`, `webp`, `avif` (rendered at 150 dpi by default)

Check `GET /api/v1/formats` for the current conversion table.

## Request and response examples

Run these commands from the repository root. A conversion returns HTTP 200 with metadata.

```bash
base=http://127.0.0.1:8000
curl -fsS -F file=@samples/sample_document.docx -F target_format=pdf "$base/api/v1/convert" -o result.json
cat result.json
```

```json
{
  "file_id": "0370e346e9fe43a5ae2672fd850dbede",
  "filename": "sample_document.pdf",
  "media_type": "application/pdf",
  "size_bytes": 60169,
  "source_format": "docx",
  "target_format": "pdf",
  "download_url": "/api/v1/files/0370e346e9fe43a5ae2672fd850dbede",
  "meta_url": "/api/v1/files/0370e346e9fe43a5ae2672fd850dbede/meta",
  "expires_at": "2026-12-25T21:27:58.649313+00:00",
  "extra": {
    "original_size_bytes": 37368
  }
}
```

Use the `download_url` from your response before it expires. The GET returns HTTP 200 with `Content-Type: application/pdf`.

```bash
download_path=$(python3 -c 'import json; print(json.load(open("result.json"))["download_url"])')
curl -fsS "$base$download_path" -o sample_document.pdf
```

With `direct=true`, image conversions return the file directly (`image/jpeg` and `image/png`):

```bash
curl -fsS -F file=@samples/sample_image.png -F target_format=jpeg -F direct=true "$base/api/v1/convert" -o sample_image.jpg
curl -fsS -F file=@samples/sample_photo.jpg -F target_format=png -F direct=true "$base/api/v1/convert" -o sample_photo.png
```

An unsupported binary returns HTTP 415 (the excerpt below omits the `supported_*` format lists):

```bash
curl -i -F file=@samples/unsupported.bin -F target_format=pdf "$base/api/v1/convert?lang=ru"
```

```json
{
  "error": "unsupported_format",
  "detail": "Формат файла «unsupported.bin» не поддерживается. Доступны офисные документы, изображения, аудио, видео и PDF.",
  "locale": "ru"
}
```

Convert a WAV recording to Opus or extract the original Opus track from WebM (supply your own media files):

```bash
curl -fsS -F file=@recording.wav -F target_format=opus -F audio_bitrate=160 -F direct=true "$base/api/v1/convert" -o recording.opus
curl -fsS -F file=@clip.webm -F target_format=opus -F stream_copy=true -F direct=true "$base/api/v1/convert" -o extracted.opus
```

## Endpoints

### `GET /api/v1/health`

Reports service status, available external tools (`soffice`, `pandoc`, `ffmpeg`, `ffprobe`, `gs`, `pdftoppm`, `tar`, `zstd`, `7z`, `xz`, `gzip`, `bzip2`, `lz4`), limits, and loaded locales.

### `GET /api/v1/i18n`

Returns UI strings along with `locale`, `available_locales`, and `locale_labels`. Accepts `?lang=` or `Accept-Language`.

### `GET /api/v1/formats`

Returns input and output lists, extension `aliases`, `sample_rates`, installed `video_codecs`, `archive_formats`, `pdf_compress_presets`, `pdf_image_outputs`, `max_batch_files`, `max_file_size_mb`, and a `conversions` map (for example, `conversions.wav`). A specific file may lack the track needed for a listed conversion.

### `POST /api/v1/inspect`

Accepts one multipart `file`, checks its content, and lists available `targets` without storing anything. Responses include `source_format` and `kind`. Images include oriented dimensions and a PNG preview; PDFs include page count and an optional first-page preview; media includes tracks, `duration`, and `copy_targets`. Conversion requires a separate upload.

```bash
curl -fsS -F file=@clip.mp4 "$base/api/v1/inspect"
curl -fsS -F file=@clip.mp4 -F target_format=opus -F audio_channels=1 \
  -F start_seconds=1.5 -F end_seconds=5 -F direct=true \
  "$base/api/v1/convert" -o excerpt.opus
```

The second command expects a video with sound at least five seconds long.

### `POST /api/v1/convert`

Uploads one file (`multipart/form-data`) and converts it to `target_format`.

- `file` (required) — any supported document, image, audio, or video file
- `target_format` (required) — a value from `conversions[source_format]`
- `quality` (optional) — `1`–`100`. Defaults: `90` (`jpeg`), `82` (`webp`), `75` (`avif`), `85` (`heic` and video). For lossy audio (without `audio_bitrate`), maps to bitrate and caps to mono limits when needed. Omit for lossless WebP.
- `max_dimension` (optional) — `64`–`16384` px maximum longest edge for image or video outputs
- `lossless=true` — keeps full-resolution images in document PDF exports or enables lossless WebP
- `start_seconds`, `end_seconds` — absolute clip bounds in seconds; either may be omitted, end must follow start, and encoder delay can affect exact duration
- `sample_rate` — frequency in Hz from `sample_rates[target_format]` in `/api/v1/formats`
- `audio_channels` — `1` (mono) or `2` (stereo); leave unset for encoder defaults
- `audio_bitrate` — lossy audio bitrate in kbit/s (`8`–`1536`). Opus defaults to VBR `160`. Mono caps: `opus` `256`, `ogg` `192`. FLAC, ALAC, WAV, AIFF, and WavPack reject a bitrate.
- `video_codec` — defaults to `auto`; choose from `video_codecs[target_format]` (for example `h264`, `hevc`, `vp9`, `av1`)
- `stream_copy=true` — copies default-flagged video/audio tracks (or first matching) into a compatible container without re-encoding. Cannot be combined with trimming, resampling, channel changes, resizing, quality, bitrate, or explicit codec (returns HTTP 400). Audio-only outputs omit video; GIF has no audio.
- `direct` (optional) — `false` (default) stores the file and returns JSON with `download_url`, `meta_url`, and `extra.original_size_bytes`; `true` streams the file directly with `X-Original-Size-Bytes` and stores nothing

### `POST /api/v1/convert/batch`

Converts multiple files to `target_format` and packs them into an archive (`tar.zst` by default).

- `files` (required) — list of files (up to `MAX_BATCH_FILES`)
- `target_format` — must be valid for every input
- `archive_format` — `zip`, `7z`, `tar.zst` (default), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, or `tar`
- all other conversion parameters except `direct` apply to every file

### `POST /api/v1/pdf/merge`

Merges PDFs in request order. Returns `extra.input_count`, `extra.page_count`, and `extra.original_size_bytes` (sum of input sizes); top-level `size_bytes` is the merged PDF size.

```bash
curl -fsS -F files=@samples/part_1.pdf -F files=@samples/part_2.pdf "$base/api/v1/pdf/merge"
```

- `files` (required) — 2 to `MAX_BATCH_FILES` PDF files
- `output_name` (optional) — output filename (default: `merged.pdf`)

### `POST /api/v1/pdf/from-images`

Combines images in request order, one per page. `extra` fields match `/api/v1/pdf/merge`.

- `files` (required) — 1 to `MAX_BATCH_FILES` images
- `max_dimension` (optional) — `64`–`16384` px maximum longest edge per page
- `output_name` (optional) — output filename (default: `images.pdf`)

### `POST /api/v1/pdf/split`

Extracts selected pages into a single PDF, or splits every page into separate PDFs inside an archive (a 1-page PDF with empty `pages` returns a single PDF).

- `file` (required) — source PDF file
- `pages` (optional) — 1-based inclusive ranges (for example, `1,3-5`); leave empty to split all pages
- `archive_format` (optional) — archive format when splitting multiple pages (default: `tar.zst`)

### `POST /api/v1/pdf/to-images`

Renders selected PDF pages to PNG, JPEG, WebP, or AVIF (up to 100 pages per request). One selected page returns an image; multiple pages are packed into an archive.

- `file` (required) — source PDF file
- `target_format` (required) — `png`, `jpeg`, `webp`, or `avif`
- `pages` (optional) — 1-based inclusive ranges (for example, `1,3-5`); leave empty for all pages
- `quality` (optional) — `1`–`100` for JPEG, WebP, and AVIF (default: `85`)
- `max_dimension` (optional) — `64`–`16384` px maximum longest edge
- `archive_format` (optional) — archive format for multiple pages (default: `zip`)

### `POST /api/v1/pdf/compress`

Compresses a PDF with Ghostscript (`gs`). Returns `ArtifactResponse` with `extra.preset`, `extra.original_size_bytes`, and `extra.saved_percent`.

- `file` (required) — source PDF file
- `preset` (optional) — `screen`, `ebook` (default), or `printer`

### `GET /api/v1/files/{file_id}`

Downloads the artifact by its 32-character hex `file_id`.

### `GET /api/v1/files/{file_id}/meta`

Returns artifact metadata JSON without downloading the file.

### `DELETE /api/v1/files/{file_id}`

Deletes the artifact immediately (`204 No Content`).

## Error responses

Domain errors return `ErrorResponse` JSON with `error`, localized `detail`, and `locale`. `unsupported_format` also includes `supported_*` lists; `invalid_conversion` includes `source_format` and `allowed_targets`.

| HTTP Status | Error code | Cause |
| --- | --- | --- |
| `400` | `empty_file` | Uploaded file is empty |
| `400` | `invalid_conversion` | Incompatible source/target format pair |
| `400` | `invalid_options`, `media_no_audio`, `media_no_video`, `media_copy_options`, `media_copy_incompatible`, `media_invalid_codec`, `media_invalid_trim`, `media_invalid_sample_rate` | Incompatible settings, invalid clip range/sample rate, or missing track |
| `400` | `invalid_pdf_image_target` | Unsupported PDF image output format |
| `400` | `invalid_page_range`, `pdf_too_many_pages` | Invalid, out-of-bounds, or oversized (over 100 pages) PDF page selection |
| `400` | `batch_empty`, `batch_too_many`, `merge_too_few`, `merge_too_many`, `images_to_pdf_empty`, `images_to_pdf_too_many` | Invalid file count |
| `404` | `file_not_found` | Invalid, missing, or corrupted artifact metadata |
| `404` | `file_expired` | Artifact passed its TTL and was removed |
| `413` | `file_too_large`, `image_too_large` | File size or image resolution exceeds configured limit |
| `415` | `unsupported_format`, `pdf_corrupted`, `image_corrupted`, `document_unreadable`, `merge_non_pdf`, `images_to_pdf_non_image`, `split_non_pdf`, `compress_non_pdf` | Unsupported, spoofed, corrupted, or unreadable file content |
| `422` | `image_encode_failed`, `ffmpeg_failed` | Encoder failed for this file and settings |
| `422` | (FastAPI validation) | Missing required field or disallowed value (for example `archive_format=rar`) |
| `500` / `504` | `ffmpeg_no_output`, `gs_failed`, `pdf_render_failed`, `archive_failed`, `document_timeout`, `ffmpeg_timeout`, `gs_timeout` | External tool failure or timeout |
| `503` | `soffice_missing`, `pandoc_missing`, `ffprobe_missing`, `ffmpeg_missing`, `gs_missing`, `archive_tool_missing` | A required converter or archiver is missing |
