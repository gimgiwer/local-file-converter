# File Converter API

[🇺🇸 English](README.md) | [🇷🇺 Русский](README-ru.md)

Локальный FastAPI-сервис для конвертации документов, книг, таблиц, презентаций, изображений, аудио, видео и PDF. Интерфейс, Swagger UI и ReDoc работают на `127.0.0.1` без отправки файлов во внешние сервисы.

Начните с [Docker Compose](#docker-compose) или [локального запуска](#локальный-запуск). Откройте [конвертер](http://127.0.0.1:8000/) или [интерактивную документацию API](http://127.0.0.1:8000/docs).

## Быстрая проверка API

Запускайте команды из корня репозитория при запущенном сервере (нужны `curl` и Python 3). Первый запрос возвращает JSON; скачайте готовый файл по полю `download_url`.

```bash
base=http://127.0.0.1:8000
results=$(mktemp -d)
curl -fsS -F file=@samples/sample_document.docx -F target_format=pdf \
  "$base/api/v1/convert" -o "$results/result.json"
download_path=$(python3 -c 'import json, sys; print(json.load(sys.stdin)["download_url"])' < "$results/result.json")
curl -fsS "$base$download_path" -o "$results/document.pdf"
echo "$results"
```

Параметр `direct=true` сразу возвращает готовый файл. Следующие команды конвертируют PNG в JPEG и JPEG в PNG, затем отправляют неподдерживаемый файл (вернёт HTTP 415 с объяснением на русском).

```bash
curl -fsS -F file=@samples/sample_image.png -F target_format=jpeg -F direct=true \
  "$base/api/v1/convert" -o "$results/image.jpg"
curl -fsS -F file=@samples/sample_photo.jpg -F target_format=png -F direct=true \
  "$base/api/v1/convert" -o "$results/photo.png"
curl -i -F file=@samples/unsupported.bin -F target_format=pdf \
  "$base/api/v1/convert?lang=ru"
```

Примеры JSON, HTTP-кодов и вариантов скачивания собраны в [справочнике API](docs/API-ru.md#примеры-запросов-и-ответов).

## Веб-интерфейс

Перетащите файлы на страницу, вставьте их из буфера обмена или выберите одно из быстрых действий. Браузер отправляет файл на сервер для проверки, а затем загружает его снова для конвертации. Доступен предпросмотр изображений, первой страницы PDF и медиафайлов, которые поддерживает браузер. История хранит в этом браузере до 20 имён, размеров, идентификаторов и сроков действия; просроченные записи отсеиваются при открытии страницы или истории.

Выберите совместимый формат и скачайте результат. Для пакетной конвертации интерфейс показывает только форматы, доступные для всех выбранных файлов. Если перетащить PDF, появится кнопка «Открыть инструменты PDF». Поддерживаются русский и английский языки, светлая и тёмная темы, а также отдельный режим чистого чёрного фона.

При объединении PDF и сборке PDF из изображений строки можно перетаскивать в нужном порядке (на сенсорном экране — за пунктирный маркер) или двигать кнопками вверх/вниз. Порядок страниц соответствует списку. Результат сравнивает общий размер исходников с размером нового PDF.

Сервис не использует учётные записи и аутентификацию — оставляйте его на localhost. Любой, у кого есть доступ к сервису и ссылка на скачивание, сможет открыть файл, пока он не удалится (по умолчанию через 30 минут). Параметр `direct=true` возвращает один файл без сохранения на диске.

## Поддерживаемые форматы

- **Документы и книги** — DOCX, DOC, ODT, RTF, TXT, Markdown, RST, Org, Textile, EPUB и FB2. Экспорт в PDF идёт через LibreOffice. При конвертации разметки может измениться вёрстка или пропасть встроенные объекты.
- **Таблицы и презентации** — XLSX, XLS, ODS, CSV, TSV, а также PPTX, PPT и ODP. Обе группы экспортируются в PDF.
- **Аудио** — конвертация аудио или извлечение дорожки из видео в Opus, FLAC, WAV, MP3, AAC, M4A, ALAC, Ogg Vorbis, AIFF, WavPack, WMA, AC-3 и E-AC-3.
- **Видео** — MP4, MOV, WebM, MKV, AVI, MPEG-TS и GIF. Доступные кодеки зависят от установленной сборки FFmpeg. Совместимые дорожки можно копировать без перекодирования. Действие **«Извлечь звук»** выбирает аудиоконтейнер с поддержкой копирования потока, если это возможно. Без копирования доступны обрезка, выбор моно/стерео, частоты дискретизации и качества.
- **Изображения** — PNG, JPEG, WebP, AVIF, HEIC, BMP, TIFF, GIF, ICO, TGA, QOI, JPEG 2000, PPM и PCX. PSD поддерживается только на вход. Сохраняется только первый кадр, с учётом ориентации EXIF. JPEG использует полную цветовую дискретизацию (4:4:4), а WebP поддерживает режим без потерь. Изображения можно сохранить в PDF. JPEG, BMP, PPM, PCX и PDF заменяют прозрачность белым фоном.
- **PDF-инструменты** — объединение (от 2 PDF), сборка PDF из изображений (от 1 поддерживаемого изображения), PDF в изображения (PNG, JPEG, WebP, AVIF, до 100 страниц за запрос, с диапазонами страниц и архивами), извлечение страниц (`1,3-5` или все страницы в архиве) и сжатие через Ghostscript (`screen`, `ebook`, `printer`).
- **Архивы** — zip, 7z, tar.zst (по умолчанию), tar.xz, tar.lz4, tar.gz, tar.bz2 и tar.

## Системные зависимости

- Python 3.12+ (по умолчанию 3.14, задаётся в `.python-version`) и [`uv`](https://docs.astral.sh/uv/)
- LibreOffice (`soffice`) с Writer, Calc, Impress и шрифтами кириллицы (`fonts-dejavu-core` / `fonts-liberation`)
- FFmpeg с `ffprobe`, протоколом `fd` и нужными кодеками, включая `libopus`
- Pandoc с `--sandbox` для разметки, текста и книг
- Poppler (`pdftoppm`) для предварительного просмотра PDF
- Ghostscript (`gs`) для сжатия и рендеринга PDF
- `tar` с `zstd`, `xz` (`xz-utils`), `gzip`, `bzip2` и `lz4` для сжатых tar-архивов
- `7z` (`7zip`) для архивов `.7z` (`zip` создаётся стандартной библиотекой Python)

## Локальный запуск

```bash
uv sync --frozen
uv run uvicorn file_converter.main:app --host 127.0.0.1 --port 8000 --reload
```

Чтобы изменить значения по умолчанию, скопируйте `.env.example` в `.env`. Переменные окружения оболочки имеют приоритет над `.env`. Например, префикс `DEFAULT_LOCALE=ru` запустит сервис с русским языком.

- Веб-интерфейс — `http://127.0.0.1:8000/`
- Swagger UI — `http://127.0.0.1:8000/docs`
- ReDoc — `http://127.0.0.1:8000/redoc`
- Проверка состояния — `http://127.0.0.1:8000/api/v1/health`

## Docker Compose

```bash
docker compose up --build -d
```

Контейнер использует Python 3.14 на Debian Trixie, запускает Uvicorn от имени UID `10001` с read-only корневой ФС, `cap_drop: [ALL]` и `no-new-privileges`, хранит результаты в именованном томе `/app/storage` и проверяет `/api/v1/health`. Порт публикуется только на `127.0.0.1`.

## Примеры для пакетов и PDF

```bash
base=http://127.0.0.1:8000

# Экспортировать первую страницу PDF в JPEG
curl -fsS -F file=@samples/part_1.pdf -F target_format=jpeg -F pages=1 -F quality=85 \
  "$base/api/v1/pdf/to-images" -o page1.json

# Сжать PDF с профилем ebook
curl -fsS -F file=@samples/part_1.pdf -F preset=ebook \
  "$base/api/v1/pdf/compress" -o compressed.json

# Пакетно конвертировать изображения в WebP и собрать tar.zst
curl -fsS -F files=@samples/sample_image.png -F files=@samples/sample_photo.jpg \
  -F target_format=webp -F archive_format=tar.zst \
  "$base/api/v1/convert/batch" -o batch.json
```

Каждый JSON-ответ содержит `download_url`, по которому файл можно скачать до истечения срока хранения.

## Настройки

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `PORT` | `8000` | Порт Docker Compose на `127.0.0.1` |
| `STORAGE_DIR` | `./storage` | Каталог временных результатов |
| `FILE_TTL_SECONDS` | `1800` | Срок хранения результата в секундах |
| `CLEANUP_INTERVAL_SECONDS` | `60` | Интервал фоновой очистки в секундах |
| `MAX_FILE_SIZE_MB` | `512` | Максимальный размер одного файла в МиБ |
| `MAX_BATCH_FILES` | `20` | Максимальное число файлов в пакетной конвертации, объединении PDF или сборке PDF из изображений |
| `MAX_CONCURRENT_JOBS` | `4` | Максимальное число тяжёлых задач одновременно |
| `MAX_IMAGE_PIXELS` | `40000000` | Лимит числа пикселей (защита от decompression bomb) |
| `SOFFICE_TIMEOUT_SECONDS` | `60` | Тайм-аут процессов LibreOffice и Ghostscript в секундах |
| `DEFAULT_LOCALE` | `en` | Язык по умолчанию для ошибок и веб-интерфейса (`en`, `ru` или добавленный `<lang>.json`) |

## Добавление языка

Создайте `src/file_converter/locales/<lang>.json` по структуре `en.json` с разделами `errors` и `ui`. При запуске загрузчик сам найдёт все `*.json` и подставит английский текст для отсутствующих ключей.

## Тесты и проверки

Интеграционные тесты используют перечисленные системные конвертеры. Для проверки извлечённого текста сгенерированных PDF установите `poppler-utils`.

```bash
uv run ruff format --check
uv run ruff check --output-format=concise
uv run pytest -q --tb=short
```

## Лицензия

Проект распространяется по GNU Affero General Public License v3.0 или более поздней версии. Условия альтернативного или коммерческого лицензирования частей, принадлежащих автору проекта, можно запросить отдельно. Контакт — [gimgiwer](https://github.com/gimgiwer).
