# File Converter API Reference

Interactive OpenAPI documentation is built in:

- **Swagger UI:** `/docs` (`displayRequestDuration`, `tryItOutEnabled`)
- **ReDoc:** `/redoc`
- **OpenAPI JSON schema:** `/openapi.json`

Every HTTP response includes an `X-Process-Time-Ms` header. File downloads also set `X-Content-Type-Options: nosniff`.

## Localization (i18n)

Error messages and web UI strings live in separate JSON files under `src/file_converter/locales/` (`en.json` and `ru.json`). Locale resolution order:

1. Query parameter `?lang=<code>` (for example, `?lang=ru`)
2. `Accept-Language` HTTP header parsed with `q` weights (tags with `q <= 0` are ignored)
3. Environment variable `DEFAULT_LOCALE` (default: `en`)
4. Fallback to `en`

To add a new language, add `src/file_converter/locales/<lang>.json` with `errors` and `ui` keys; no Python changes are required.

## Supported Formats (Auto-Detected from Content)

- **Documents → PDF:** `docx`, `doc`, `odt`, `rtf`, `xlsx`, `xls`, `ods`, `pptx`, `ppt`, `odp`
- **Image inputs:** `png`, `jpeg` (`jpg`), `webp`, `avif`, `heic` (`heif`), `bmp`, `tiff` (`tif`), `gif`, `ico`
- **Image outputs:** `png`, `jpeg`, `webp`, `avif`, `pdf`
- **Batch / split archives:** `zip`, `7z`, `tar.zst` (default), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, `tar`
- **PDF compression presets:** `screen` (72 dpi), `ebook` (150 dpi), `printer` (300 dpi)

## Endpoints

### `GET /api/v1/health`

Checks service status, available external tools (`soffice`, `gs`, `tar`, `zstd`, `7z`, `xz`, `gzip`, `bzip2`, `lz4`), limits, and loaded locales.

### `GET /api/v1/i18n`

Returns UI strings for the resolved locale. Accepts optional `?lang=` or `Accept-Language`.

### `GET /api/v1/formats`

Returns `documents`, `image_inputs`, `image_outputs`, `archive_formats`, `pdf_compress_presets`, and per-format `conversions`.

### `POST /api/v1/convert`

Uploads one file (`multipart/form-data`) and converts it to `target_format`.

- `file` (required): any supported document or image
- `target_format` (required): `pdf`, `png`, `jpeg` (`jpg`), `webp`, or `avif`
- `quality` (optional): `1`–`100` for `jpeg` / `webp` / `avif` (defaults: `90` JPEG, `82` WebP, `75` AVIF)
- `max_dimension` (optional): `64`–`16384` px maximum longest edge for image outputs
- `direct` (optional): `false` (default) stores the artifact and returns JSON with `download_url` and `extra.original_size_bytes`; `true` streams the converted file directly with `X-Original-Size-Bytes` and zero disk retention

### `POST /api/v1/convert/batch`

Converts multiple files to `target_format` and packs them into an archive (`tar.zst` by default).

- `files` (required): list of uploaded files (up to `MAX_BATCH_FILES`)
- `target_format` (required): `pdf`, `png`, `jpeg`, `webp`, or `avif`
- `archive_format` (optional): `zip`, `7z`, `tar.zst`, `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, or `tar` (default: `tar.zst`)
- `quality` (optional): `1`–`100` for `jpeg` / `webp` / `avif`
- `max_dimension` (optional): `64`–`16384` px maximum longest edge for image outputs

### `POST /api/v1/pdf/merge`

Merges two or more valid PDF files into a single PDF document.

- `files` (required): 2 to `MAX_BATCH_FILES` PDF files
- `output_name` (optional): output filename (default: `merged.pdf`)

### `POST /api/v1/pdf/from-images`

Combines one or more supported images (`PNG`, `JPEG`, `WebP`, `AVIF`, `HEIC`, `BMP`, `TIFF`, `GIF`, `ICO`) into a multi-page PDF.

- `files` (required): 1 to `MAX_BATCH_FILES` images
- `max_dimension` (optional): `64`–`16384` px maximum longest edge per page
- `output_name` (optional): output filename (default: `images.pdf`)

### `POST /api/v1/pdf/split`

Extracts selected pages into a single PDF, or splits every page into separate PDFs inside an archive.

- `file` (required): source PDF file
- `pages` (optional): 1-based inclusive page ranges (for example, `1,3-5`). Leave empty to split all pages into an archive.
- `archive_format` (optional): `zip`, `7z`, `tar.zst` (default), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, or `tar` when splitting all pages

### `POST /api/v1/pdf/compress`

Compresses a PDF via Ghostscript (`gs`).

- `file` (required): source PDF file
- `preset` (optional): `screen`, `ebook` (default), or `printer`

Returns `ArtifactResponse` with `extra.preset`, `extra.original_size_bytes`, and `extra.saved_percent`.

### `GET /api/v1/files/{file_id}`

Downloads the converted artifact by its 32-character hex `file_id` (`X-Content-Type-Options: nosniff`).

### `GET /api/v1/files/{file_id}/meta`

Returns the artifact metadata JSON without downloading the binary payload.

### `DELETE /api/v1/files/{file_id}`

Deletes the artifact immediately (`204 No Content`).

## Error Responses

All domain errors return `ErrorResponse` JSON with `error`, localized `detail`, and resolved `locale`.

| HTTP Status | Error code | Cause |
| --- | --- | --- |
| `400` | `empty_file` | Uploaded file is empty |
| `400` | `invalid_conversion` | Incompatible source/target format pair |
| `400` | `invalid_page_range` | Invalid or out-of-bounds PDF page specification |
| `400` | `batch_empty`, `batch_too_many`, `merge_too_few`, `merge_too_many`, `images_to_pdf_empty`, `images_to_pdf_too_many` | Invalid file count |
| `404` | `file_not_found` | Invalid, missing, or corrupted artifact metadata |
| `404` | `file_expired` | Artifact passed its TTL and was removed |
| `413` | `file_too_large`, `image_too_large` | File size or image resolution exceeds configured limit |
| `415` | `unsupported_format`, `pdf_corrupted`, `merge_non_pdf`, `images_to_pdf_non_image`, `split_non_pdf`, `compress_non_pdf` | Unsupported, spoofed, or corrupted file content |
| `422` | (FastAPI validation) | Missing required field or disallowed value (for example `archive_format=rar`) |
| `500` / `504` | `soffice_failed`, `soffice_timeout`, `gs_failed`, `gs_timeout`, `archive_failed`, etc. | External tool error or timeout |
