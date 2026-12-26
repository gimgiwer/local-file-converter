# Справочник File Converter API

[🇺🇸 English](API.md) | [🇷🇺 Русский](API-ru.md)

- **Swagger UI** — `/docs` (`displayRequestDuration`, `tryItOutEnabled`)
- **ReDoc** — `/redoc`
- **Схема OpenAPI** — `/openapi.json`

Каждый HTTP-ответ содержит заголовок `X-Process-Time-Ms`. При скачивании файлов также ставится `X-Content-Type-Options: nosniff`.

## Локализация

Тексты ошибок и интерфейса хранятся в JSON-файлах в `src/file_converter/locales/` (`en.json` и `ru.json`). Язык выбирается в следующем порядке:

1. параметр запроса `?lang=<code>` (например, `?lang=ru`);
2. заголовок `Accept-Language` с учётом весов `q` (теги с `q <= 0` игнорируются);
3. переменная окружения `DEFAULT_LOCALE` (по умолчанию `en`);
4. резервный язык `en`.

Чтобы добавить язык, создайте `src/file_converter/locales/<lang>.json` с разделами `errors` и `ui`. Править Python-код не нужно.

## Поддерживаемые форматы

Сервер определяет тип файла по содержимому. Для обычного текста и файлов с разделителями нужны подходящее расширение и корректная кодировка UTF-8. Устаревшие форматы Office используют общий контейнер, поэтому приложение определяется по расширению.

Каждая группа документов поддерживает конвертацию внутри себя и экспорт в PDF.

- **Текст и книги** — `docx`, `doc`, `odt`, `rtf`, `txt`, `md`, `rst`, `org`, `textile`, `epub`, `fb2`
- **Таблицы** — `xlsx`, `xls`, `ods`, `csv`, `tsv` (в файле с разделителями создаётся один лист)
- **Презентации** — `pptx`, `ppt`, `odp`
- **Аудио** — `opus`, `flac`, `mp3`, `wav`, `aac`, `m4a` (AAC), `alac` (M4A), `ogg` (Vorbis), `aiff`, `wv`, `wma`, `ac3`, `eac3`
- **Видео** — `mp4`, `mov`, `webm`, `mkv`, `avi`, `ts`, `gif` (видео со звуком можно преобразовать в аудиоформат)
- **Изображения** — `png`, `jpeg` (`jpg`), `webp`, `avif`, `heic` (`heif`), `bmp`, `tiff` (`tif`), `gif`, `ico`, `tga`, `qoi`, `jp2`, `ppm`, `pcx` (PSD только на вход; обрабатывается только первый кадр; изображения экспортируются в PDF)
- **Пакетные архивы** — `zip`, `7z`, `tar.zst` (по умолчанию), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2`, `tar`
- **Профили сжатия PDF** — `screen` (72 dpi), `ebook` (150 dpi), `printer` (300 dpi)
- **Изображения из PDF** — `png`, `jpeg`, `webp`, `avif` (по умолчанию рендерятся в 150 dpi)

Актуальную таблицу конвертаций возвращает `GET /api/v1/formats`.

## Примеры запросов и ответов

Запускайте команды из корня репозитория. Конвертация возвращает HTTP 200 с метаданными.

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

Используйте `download_url` из ответа до истечения срока действия. GET вернёт HTTP 200 с `Content-Type: application/pdf`.

```bash
download_path=$(python3 -c 'import json; print(json.load(open("result.json"))["download_url"])')
curl -fsS "$base$download_path" -o sample_document.pdf
```

С параметром `direct=true` конвертация изображений сразу возвращает файл (`image/jpeg` и `image/png`):

```bash
curl -fsS -F file=@samples/sample_image.png -F target_format=jpeg -F direct=true "$base/api/v1/convert" -o sample_image.jpg
curl -fsS -F file=@samples/sample_photo.jpg -F target_format=png -F direct=true "$base/api/v1/convert" -o sample_photo.png
```

Неподдерживаемый бинарный файл возвращает HTTP 415 (в фрагменте ниже опущены списки `supported_*`):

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

Конвертация WAV в Opus и извлечение дорожки Opus из WebM (подставьте свои файлы):

```bash
curl -fsS -F file=@recording.wav -F target_format=opus -F audio_bitrate=160 -F direct=true "$base/api/v1/convert" -o recording.opus
curl -fsS -F file=@clip.webm -F target_format=opus -F stream_copy=true -F direct=true "$base/api/v1/convert" -o extracted.opus
```

## Методы API

### `GET /api/v1/health`

Проверяет состояние сервиса, наличие внешних инструментов (`soffice`, `pandoc`, `ffmpeg`, `ffprobe`, `gs`, `pdftoppm`, `tar`, `zstd`, `7z`, `xz`, `gzip`, `bzip2`, `lz4`), ограничения и загруженные локали.

### `GET /api/v1/i18n`

Возвращает строки интерфейса вместе с `locale`, `available_locales` и `locale_labels`. Принимает `?lang=` и `Accept-Language`.

### `GET /api/v1/formats`

Возвращает списки входных и выходных форматов, псевдонимы расширений `aliases`, `sample_rates`, доступные `video_codecs`, `archive_formats`, `pdf_compress_presets`, `pdf_image_outputs`, `max_batch_files`, `max_file_size_mb` и объект `conversions` (например, `conversions.wav`). Конкретный файл может не содержать дорожку, нужную для выбранной операции.

### `POST /api/v1/inspect`

Принимает один multipart-файл, определяет содержимое и возвращает доступные `targets` без сохранения на диск. Ответ содержит `source_format` и `kind`. Для изображений возвращаются размеры с учётом ориентации и PNG-превью; для PDF — количество страниц и (если доступно) превью первой страницы; для медиафайлов — дорожки, `duration` и `copy_targets`. Для самой конвертации файл нужно загрузить отдельным запросом.

```bash
curl -fsS -F file=@clip.mp4 "$base/api/v1/inspect"
curl -fsS -F file=@clip.mp4 -F target_format=opus -F audio_channels=1 \
  -F start_seconds=1.5 -F end_seconds=5 -F direct=true \
  "$base/api/v1/convert" -o excerpt.opus
```

Вторая команда ожидает видео со звуком длительностью не меньше пяти секунд.

### `POST /api/v1/convert`

Загружает один файл (`multipart/form-data`) и конвертирует его в `target_format`.

- `file` (обязательно) — любой поддерживаемый документ, изображение, аудио или видео
- `target_format` (обязательно) — значение из `conversions[source_format]`
- `quality` (необязательно) — `1`–`100`. По умолчанию: `90` (`jpeg`), `82` (`webp`), `75` (`avif`), `85` (`heic` и видео). Для аудио с потерями (без `audio_bitrate`) переводится в битрейт с ограничением под моно. Для lossless WebP не указывайте.
- `max_dimension` (необязательно) — максимальная длина большей стороны (`64`–`16384` px) для изображений и видео
- `lossless=true` — сохраняет полное разрешение изображений в PDF или включает lossless WebP
- `start_seconds`, `end_seconds` — абсолютные границы фрагмента в секундах; любую можно опустить, конец должен быть позже начала, а задержка кодека может немного сдвинуть длительность
- `sample_rate` — частота в Гц из `sample_rates[target_format]` в `/api/v1/formats`
- `audio_channels` — `1` (моно) или `2` (стерео); без параметра используются настройки кодека
- `audio_bitrate` — битрейт аудио с потерями в кбит/с (`8`–`1536`). Для Opus по умолчанию VBR `160`. Пределы для моно: `opus` `256`, `ogg` `192`. FLAC, ALAC, WAV, AIFF и WavPack битрейт не принимают.
- `video_codec` — по умолчанию `auto`; выберите значение из `video_codecs[target_format]` (например `h264`, `hevc`, `vp9`, `av1`)
- `stream_copy=true` — копирует дорожки видео и аудио с флагом `default` (иначе первые найденные) в совместимый контейнер без перекодирования. Нельзя совмещать с обрезкой, изменением частоты, каналов, размера, качества, битрейта или явным выбором кодека (HTTP 400). При экспорте только звука видео опускается; GIF не содержит аудио.
- `direct` (необязательно) — при `false` (по умолчанию) результат сохраняется и возвращается JSON с `download_url`, `meta_url` и `extra.original_size_bytes`; при `true` файл передаётся напрямую с заголовком `X-Original-Size-Bytes` без записи в хранилище

### `POST /api/v1/convert/batch`

Конвертирует несколько файлов в `target_format` и собирает результаты в архив (по умолчанию `tar.zst`).

- `files` (обязательно) — список файлов (не больше `MAX_BATCH_FILES`)
- `target_format` — должен поддерживаться каждым входным файлом
- `archive_format` — `zip`, `7z`, `tar.zst` (по умолчанию), `tar.xz`, `tar.lz4`, `tar.gz`, `tar.bz2` или `tar`
- остальные параметры конвертации, кроме `direct`, применяются ко всем файлам

### `POST /api/v1/pdf/merge`

Объединяет PDF в порядке полей `files`. Возвращает `extra.input_count`, `extra.page_count` и `extra.original_size_bytes` (сумму размеров исходников); `size_bytes` содержит размер итогового PDF.

```bash
curl -fsS -F files=@samples/part_1.pdf -F files=@samples/part_2.pdf "$base/api/v1/pdf/merge"
```

- `files` (обязательно) — от 2 до `MAX_BATCH_FILES` PDF
- `output_name` (необязательно) — имя результата (по умолчанию `merged.pdf`)

### `POST /api/v1/pdf/from-images`

Создаёт PDF из изображений в порядке полей `files`, по одному изображению на страницу. Поля `extra` совпадают с `/api/v1/pdf/merge`.

- `files` (обязательно) — от 1 до `MAX_BATCH_FILES` изображений
- `max_dimension` (необязательно) — максимальная длина большей стороны страницы (`64`–`16384` px)
- `output_name` (необязательно) — имя результата (по умолчанию `images.pdf`)

### `POST /api/v1/pdf/split`

Извлекает выбранные страницы в один PDF либо разбивает все страницы на отдельные PDF внутри архива (для одностраничного PDF с пустым `pages` вернётся один PDF).

- `file` (обязательно) — исходный PDF
- `pages` (необязательно) — диапазоны страниц с нумерацией от 1 (например, `1,3-5`); пустое значение разбивает все страницы
- `archive_format` (необязательно) — формат архива при разбиении нескольких страниц (по умолчанию `tar.zst`)

### `POST /api/v1/pdf/to-images`

Рендерит выбранные страницы PDF в PNG, JPEG, WebP или AVIF (до 100 страниц за запрос). Одна выбранная страница возвращается изображением; несколько страниц упаковываются в архив.

- `file` (обязательно) — исходный PDF
- `target_format` (обязательно) — `png`, `jpeg`, `webp` или `avif`
- `pages` (необязательно) — диапазоны страниц с нумерацией от 1 (например, `1,3-5`); пустое значение рендерит все страницы
- `quality` (необязательно) — `1`–`100` для JPEG, WebP и AVIF (по умолчанию `85`)
- `max_dimension` (необязательно) — максимальная длина большей стороны (`64`–`16384` px)
- `archive_format` (необязательно) — формат архива для нескольких страниц (по умолчанию `zip`)

### `POST /api/v1/pdf/compress`

Сжимает PDF через Ghostscript (`gs`). Возвращает `ArtifactResponse` с `extra.preset`, `extra.original_size_bytes` и `extra.saved_percent`.

- `file` (обязательно) — исходный PDF
- `preset` (необязательно) — `screen`, `ebook` (по умолчанию) или `printer`

### `GET /api/v1/files/{file_id}`

Скачивает артефакт по 32-символьному шестнадцатеричному `file_id`.

### `GET /api/v1/files/{file_id}/meta`

Возвращает JSON с метаданными результата без скачивания файла.

### `DELETE /api/v1/files/{file_id}`

Немедленно удаляет артефакт (`204 No Content`).

## Ошибки

Доменные ошибки возвращаются как `ErrorResponse` с полями `error`, локализованным `detail` и `locale`. В `unsupported_format` также передаются списки `supported_*`, а в `invalid_conversion` — `source_format` и `allowed_targets`.

| HTTP-код | Код ошибки | Причина |
| --- | --- | --- |
| `400` | `empty_file` | Загруженный файл пуст |
| `400` | `invalid_conversion` | Несовместимая пара исходного и целевого формата |
| `400` | `invalid_options`, `media_no_audio`, `media_no_video`, `media_copy_options`, `media_copy_incompatible`, `media_invalid_codec`, `media_invalid_trim`, `media_invalid_sample_rate` | Несовместимые настройки, неверный диапазон клипа/частота или отсутствующая дорожка |
| `400` | `invalid_pdf_image_target` | Неподдерживаемый формат изображения для PDF |
| `400` | `invalid_page_range`, `pdf_too_many_pages` | Неверный, выходящий за границы или слишком большой (более 100 страниц) диапазон страниц |
| `400` | `batch_empty`, `batch_too_many`, `merge_too_few`, `merge_too_many`, `images_to_pdf_empty`, `images_to_pdf_too_many` | Неверное количество файлов |
| `404` | `file_not_found` | Неверные, отсутствующие или повреждённые метаданные результата |
| `404` | `file_expired` | Срок хранения результата истёк |
| `413` | `file_too_large`, `image_too_large` | Превышен размер файла или разрешение изображения |
| `415` | `unsupported_format`, `pdf_corrupted`, `image_corrupted`, `document_unreadable`, `merge_non_pdf`, `images_to_pdf_non_image`, `split_non_pdf`, `compress_non_pdf` | Неподдерживаемое, подменённое, повреждённое или нечитаемое содержимое |
| `422` | `image_encode_failed`, `ffmpeg_failed` | Кодировщик не смог обработать файл с этими настройками |
| `422` | (валидация FastAPI) | Не заполнено обязательное поле или указано запрещённое значение (например, `archive_format=rar`) |
| `500` / `504` | `ffmpeg_no_output`, `gs_failed`, `pdf_render_failed`, `archive_failed`, `document_timeout`, `ffmpeg_timeout`, `gs_timeout` | Ошибка внешнего инструмента или превышение тайм-аута |
| `503` | `soffice_missing`, `pandoc_missing`, `ffprobe_missing`, `ffmpeg_missing`, `gs_missing`, `archive_tool_missing` | Не установлен нужный конвертер или архиватор |
