# File Converter API

[🇺🇸 English](README.md) | [🇷🇺 Русский](README-ru.md)

Local FastAPI service for converting documents, books, spreadsheets, presentations, images, audio, video, and PDFs. The web UI, Swagger UI, and ReDoc run on `127.0.0.1` without sending files to external services.

Start with [Docker Compose](#docker-compose) or a [local run](#local-run). Open [the converter](http://127.0.0.1:8000/) or the [interactive API](http://127.0.0.1:8000/docs).

## Try the API

Run these commands from the repository root with the server running (requires `curl` and Python 3). The first request returns JSON; fetch the converted file via its `download_url`.

```bash
base=http://127.0.0.1:8000
results=$(mktemp -d)
curl -fsS -F file=@samples/sample_document.docx -F target_format=pdf \
  "$base/api/v1/convert" -o "$results/result.json"
download_path=$(python3 -c 'import json, sys; print(json.load(sys.stdin)["download_url"])' < "$results/result.json")
curl -fsS "$base$download_path" -o "$results/document.pdf"
echo "$results"
```

Set `direct=true` to return the converted file in one response. The commands below convert PNG to JPEG and JPEG to PNG, then send an unsupported binary file (returns HTTP 415 in Russian).

```bash
curl -fsS -F file=@samples/sample_image.png -F target_format=jpeg -F direct=true \
  "$base/api/v1/convert" -o "$results/image.jpg"
curl -fsS -F file=@samples/sample_photo.jpg -F target_format=png -F direct=true \
  "$base/api/v1/convert" -o "$results/photo.png"
curl -i -F file=@samples/unsupported.bin -F target_format=pdf \
  "$base/api/v1/convert?lang=ru"
```

See the [API reference](docs/API.md#request-and-response-examples) for JSON fields, HTTP status codes, and download options.

## Browser interface

Drop files on the page, paste from the clipboard, or pick a quick action. The browser uploads each file to the server for inspection and again for conversion. You can preview images, the first page of a PDF, and media your browser can play. Export history keeps up to 20 names, sizes, IDs, and expiration times in this browser; expired entries are filtered out when opening the page or history.

Pick a compatible output and download the result. For a batch, the interface shows only formats shared by all inputs. Drop a PDF to get a button that opens it in PDF tools. The interface supports English and Russian, light and dark themes, and an optional pure black background.

For PDF merging and image assembly, drag a row into position or use its up and down buttons (on touch screens, drag the dotted handle). The page order follows the list. Results compare the combined size of all inputs with the new PDF.

The service has no accounts or authentication. Keep it on localhost. Anyone with access to the service and a download link can fetch that file until it expires (30 minutes by default). Send `direct=true` to return a single file without storing it.

## Supported formats

- **Documents and books** — DOCX, DOC, ODT, RTF, TXT, Markdown, RST, Org, Textile, EPUB, and FB2. Export to PDF uses LibreOffice. Markup conversion can alter layout or drop embedded objects.
- **Tables and slides** — XLSX, XLS, ODS, CSV, TSV, and PPTX, PPT, ODP. Both groups also export to PDF.
- **Audio** — convert audio or extract a video soundtrack to Opus, FLAC, WAV, MP3, AAC, M4A, ALAC, Ogg Vorbis, AIFF, WavPack, WMA, AC-3, or E-AC-3.
- **Video** — MP4, MOV, WebM, MKV, AVI, MPEG-TS, or GIF. Available codecs depend on the local FFmpeg build. Select stream copying to avoid re-encoding compatible tracks. **Extract audio** picks a stream-copyable audio container when available. Turn off copying to trim, pick mono or stereo, change sample rate, or adjust encoding quality.
- **Images** — PNG, JPEG, WebP, AVIF, HEIC, BMP, TIFF, GIF, ICO, TGA, QOI, JPEG 2000, PPM, and PCX. PSD is input only. Only the first frame is exported, with EXIF orientation applied. JPEG uses 4:4:4 chroma subsampling; WebP supports lossless mode. Images can also be saved as PDF. JPEG, BMP, PPM, PCX, and PDF replace transparency with white.
- **PDF tools** — merge (2+ PDFs), images-to-PDF (1+ supported images), PDF-to-images (PNG, JPEG, WebP, AVIF, up to 100 pages per request, with page ranges and archives), split / page-range extraction (`1,3-5` or all pages archived), and Ghostscript compression (`screen`, `ebook`, `printer`).
- **Archives** — zip, 7z, tar.zst (default), tar.xz, tar.lz4, tar.gz, tar.bz2, and tar.

## System dependencies

- Python 3.12+ (defaults to 3.14 via `.python-version`) and [`uv`](https://docs.astral.sh/uv/)
- LibreOffice (`soffice`) with Writer, Calc, Impress, and Cyrillic fonts (`fonts-dejavu-core` / `fonts-liberation`)
- FFmpeg with `ffprobe`, the `fd` protocol, and desired encoders (including `libopus` for Opus)
- Pandoc with `--sandbox` for markup, text, and book conversions
- Poppler (`pdftoppm`) for optional PDF previews
- Ghostscript (`gs`) for PDF compression and page rendering
- `tar` with `zstd`, `xz` (`xz-utils`), `gzip`, `bzip2`, and `lz4` for compressed tar archives
- `7z` (`7zip`) for `.7z` archives (`zip` uses Python's stdlib `zipfile`)

## Local run

```bash
uv sync --frozen
uv run uvicorn file_converter.main:app --host 127.0.0.1 --port 8000 --reload
```

Copy `.env.example` to `.env` to change defaults; shell environment variables take precedence over `.env`. For example, prefix the command with `DEFAULT_LOCALE=ru` to start in Russian.

- Web UI — `http://127.0.0.1:8000/`
- Swagger UI — `http://127.0.0.1:8000/docs`
- ReDoc — `http://127.0.0.1:8000/redoc`
- Health check — `http://127.0.0.1:8000/api/v1/health`

## Docker Compose

```bash
docker compose up --build -d
```

The container uses Python 3.14 on Debian Trixie, runs Uvicorn as UID `10001` on a read-only root filesystem with `cap_drop: [ALL]` and `no-new-privileges`, stores results in a named volume at `/app/storage`, and checks `/api/v1/health`. The published port binds to `127.0.0.1` only.

## Batch and PDF examples

```bash
base=http://127.0.0.1:8000

# Export page 1 of a PDF as JPEG directly
curl -fsS -F file=@samples/part_1.pdf -F target_format=jpeg -F pages=1 -F quality=85 \
  "$base/api/v1/pdf/to-images" -o page1.json

# Compress a PDF with the ebook preset
curl -fsS -F file=@samples/part_1.pdf -F preset=ebook \
  "$base/api/v1/pdf/compress" -o compressed.json

# Batch-convert images to WebP and pack into tar.zst
curl -fsS -F files=@samples/sample_image.png -F files=@samples/sample_photo.jpg \
  -F target_format=webp -F archive_format=tar.zst \
  "$base/api/v1/convert/batch" -o batch.json
```

Each JSON response includes a `download_url` to fetch the result before it expires.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `PORT` | `8000` | Port published by Docker Compose on `127.0.0.1` |
| `STORAGE_DIR` | `./storage` | Directory for temporary output artifacts |
| `FILE_TTL_SECONDS` | `1800` | Retention time in seconds before automatic deletion |
| `CLEANUP_INTERVAL_SECONDS` | `60` | Background cleanup interval in seconds |
| `MAX_FILE_SIZE_MB` | `512` | Per-file upload limit in MiB |
| `MAX_BATCH_FILES` | `20` | Maximum files per batch, merge, or images-to-PDF request |
| `MAX_CONCURRENT_JOBS` | `4` | Maximum concurrent heavy conversion/PDF jobs |
| `MAX_IMAGE_PIXELS` | `40000000` | Maximum image pixel count (decompression-bomb guard) |
| `SOFFICE_TIMEOUT_SECONDS` | `60` | LibreOffice/Ghostscript subprocess timeout in seconds |
| `DEFAULT_LOCALE` | `en` | Default locale for errors and web UI (`en`, `ru`, or any added `<lang>.json`) |

## Adding a new language

Create `src/file_converter/locales/<lang>.json` matching the structure of `en.json` (`errors` and `ui` sections). The loader discovers all `*.json` files at startup and falls back to English for missing keys.

## Tests and checks

The integration tests require the system converters above. Install `poppler-utils` to verify extracted text from generated PDFs.

```bash
uv run ruff format --check
uv run ruff check --output-format=concise
uv run pytest -q --tb=short
```

## License

Licensed under the GNU Affero General Public License v3.0 or later. Alternative or commercial licensing terms are available upon request for portions owned by the project author. Contact [gimgiwer](https://github.com/gimgiwer).
