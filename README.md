# File Converter API

A lightweight, self-hosted REST API and web UI for converting office documents to PDF, converting images across modern and legacy formats (`PNG`, `JPEG`, `WebP`, `AVIF`, `HEIC`/`HEIF`, `BMP`, `TIFF`, `GIF`, `ICO`) and to `PDF`, batch archiving (`zip`, `7z`, `tar.zst`, `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, `tar`), and working with PDFs (merge, split, compress, images-to-PDF).

The Python service is thin FastAPI glue in the Unix tradition: all real processing is delegated to `soffice --headless` (LibreOffice), `Pillow` + `pillow-heif`, `pypdf`, `Ghostscript` (`gs`), `tar` (`zstd`/`xz`/`gzip`/`bzip2`/`lz4`), `7z`, and Python's standard `zipfile`.

## What It Is

- A stateless local/self-hosted converter with no database, no accounts, and no watermarks.
- Content-based format auto-detection: upload any supported document or image and pick the target format (no separate per-pair menus).
- A clean REST API with interactive OpenAPI docs (Swagger UI at `/docs`, ReDoc at `/redoc`) and optional direct streaming (`direct=true`) with zero disk retention.
- A Liquid Glass web UI at `/` (external CSS/JS, zero inline styles, system fonts only), draggable sliding segmented controls, drag-and-drop, light/dark/AMOLED themes with system auto-detection, a top-right globe language menu with system auto-detection, smart output format filtering, Before → After size comparison, and queue reordering for PDF merge / images-to-PDF.
- Temporary artifact storage with strict UUID4 hex identifiers, atomic metadata writes, and automatic TTL expiration.
- Pluggable JSON localization (`en` default, `ru` included) via `DEFAULT_LOCALE`, `?lang=`, or `Accept-Language` with `q`-value weighting.

## What It Is Not

- Not a multi-user SaaS platform: there is no user auth, database, job history, or billing.
- Not a general media transcoder: audio, video, and ebook formats are intentionally out of scope.
- Not designed for unauthenticated exposure on the public internet without a reverse proxy, auth layer, and rate limiting in front of it.

## Supported Formats

- **Documents → PDF:** `DOCX`, `DOC`, `ODT`, `RTF`, `XLSX`, `XLS`, `ODS`, `PPTX`, `PPT`, `ODP` (LibreOffice headless, balanced Writer export: 90% JPEG, 300 DPI max, bookmarks, embedded standard fonts).
- **Image inputs:** `PNG`, `JPEG`, `WebP`, `AVIF`, `HEIC`/`HEIF`, `BMP`, `TIFF`, `GIF`, `ICO`.
- **Image outputs:** `PNG`, `JPEG`, `WebP`, `AVIF`, or `PDF` (EXIF orientation normalization, white background flattening for transparent images, optional `max_dimension` downscaling, frame 0 for multi-frame files, decompression-bomb pixel limit).
- **PDF tools:** merge (2+ PDFs), images-to-PDF (1+ supported images), split / page-range extraction (`1,3-5` or all pages archived), and Ghostscript compression (`screen` / `ebook` / `printer`).
- **Archives:** `zip`, `7z`, `tar.zst` (default), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, and `tar`.

## System Dependencies

- Python 3.12+ (defaults to 3.14 via `.python-version`) and [`uv`](https://docs.astral.sh/uv/)
- LibreOffice (`soffice`) with Writer/Calc/Impress and Cyrillic fonts (`fonts-dejavu-core` / `fonts-liberation`)
- Ghostscript (`gs`) for PDF compression
- `tar` with `zstd`, `xz` (`xz-utils`), `gzip`, `bzip2`, and `lz4` for compressed tar archives
- `7z` (`7zip`) for `.7z` archives (`zip` uses Python's stdlib `zipfile`)

## Local Run

```bash
cp .env.example .env
uv sync
uv run uvicorn file_converter.main:app --reload
```

`.env` is loaded automatically via `python-dotenv` without overriding shell environment variables.

Endpoints:

- Web UI: `http://127.0.0.1:8000/`
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- Health check: `http://127.0.0.1:8000/api/v1/health`

To start with Russian as the default language:

```bash
DEFAULT_LOCALE=ru uv run uvicorn file_converter.main:app --reload
```

## Docker Compose

```bash
cp .env.example .env
docker compose up --build -d
```

The container uses `python:3.14-slim`, runs `uvicorn` directly as UID `10001` (non-root), stores temporary files in a named Docker volume at `/app/storage`, and exposes a healthcheck against `/api/v1/health`.

## Quick Examples

```bash
# Convert DOCX to PDF
curl -sS -X POST "http://127.0.0.1:8000/api/v1/convert" \
  -F "file=@samples/sample_document.docx" \
  -F "target_format=pdf"

# Convert HEIC photo to AVIF and stream directly without storing
curl -sS -X POST "http://127.0.0.1:8000/api/v1/convert" \
  -F "file=@photo.heic" \
  -F "target_format=avif" \
  -F "direct=true" \
  -o output.avif

# Compress PDF with balanced ebook preset
curl -sS -X POST "http://127.0.0.1:8000/api/v1/pdf/compress" \
  -F "file=@document.pdf" \
  -F "preset=ebook"

# Batch convert images to WebP and pack into tar.zst
curl -sS -X POST "http://127.0.0.1:8000/api/v1/convert/batch" \
  -F "files=@samples/sample_image.png" \
  -F "files=@samples/sample_photo.jpg" \
  -F "target_format=webp" \
  -F "archive_format=tar.zst"
```

Full endpoint documentation is in [`docs/API.md`](docs/API.md).

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | Server bind address |
| `PORT` | `8000` | Server port |
| `STORAGE_DIR` | `./storage` | Directory for temporary output artifacts |
| `FILE_TTL_SECONDS` | `1800` | Retention time before automatic deletion |
| `CLEANUP_INTERVAL_SECONDS` | `60` | Background cleanup interval |
| `MAX_FILE_SIZE_MB` | `25` | Per-file upload limit |
| `MAX_BATCH_FILES` | `20` | Maximum files per batch, merge, or images-to-PDF request |
| `MAX_CONCURRENT_JOBS` | `4` | Maximum concurrent heavy conversion/PDF jobs |
| `MAX_IMAGE_PIXELS` | `40000000` | Maximum image pixel count (decompression-bomb guard) |
| `SOFFICE_TIMEOUT_SECONDS` | `60` | LibreOffice/Ghostscript subprocess timeout |
| `DEFAULT_LOCALE` | `en` | Default locale for errors and web UI (`en`, `ru`, or any added `<lang>.json`) |

## Adding a New Language

Create `src/file_converter/locales/<lang>.json` following the structure of `en.json` (`errors` and `ui` sections). The loader discovers all `*.json` files automatically at startup with English fallback for any missing key.

## Tests & Checks

```bash
uv run ruff format --check
uv run ruff check --output-format=concise
uv run pytest -q --tb=short
```

## License

Licensed under the GNU General Public License v3.0 or later. Alternative or commercial licensing terms are available upon request for portions owned by the project author. Please contact [gimgiwer](https://github.com/gimgiwer).
