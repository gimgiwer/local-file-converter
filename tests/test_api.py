"""Minimal invariant-focused tests for File Converter API."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import time
import wave
import zipfile
from collections.abc import Generator
from pathlib import Path
from urllib.parse import unquote

import pillow_heif
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter

from file_converter.config import Settings
from file_converter.main import create_app
from file_converter.storage import ArtifactStore

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture()
def client(tmp_path: Path) -> Generator[TestClient]:
    app = create_app(Settings(storage_dir=tmp_path / "storage", file_ttl_seconds=60))
    with TestClient(app) as test_client:
        yield test_client


def _sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def _img_bytes(fmt: str, size: tuple[int, int] = (96, 64)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, (70, 130, 220))
    if fmt == "HEIC":
        pillow_heif.register_heif_opener()
        pillow_heif.from_pillow(img).save(buf, quality=80)
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def _media_sample(tmp_path: Path) -> tuple[bytes, bytes]:
    audio = tmp_path / "tone.wav"
    video = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.25",
            "-c:a",
            "pcm_s16le",
            str(audio),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=navy:s=160x100:d=0.25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.25",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
        timeout=60,
    )
    return audio.read_bytes(), video.read_bytes()


def test_docx_to_pdf_and_headers(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/convert",
        files={"file": ("sample_document.docx", _sample("sample_document.docx"))},
        data={"target_format": "pdf"},
    )
    assert resp.status_code == 200, resp.text
    assert "x-process-time-ms" in resp.headers
    dl = client.get(resp.json()["download_url"])
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/pdf"
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert len(PdfReader(io.BytesIO(dl.content)).pages) >= 1
    if shutil.which("pdftotext"):
        text = subprocess.run(
            ["pdftotext", "-", "-"],
            input=dl.content,
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout.decode("utf-8")
        assert "Учебный документ" in text
        assert "расчёт" in text


def test_images_rgba_heic_avif_resize_and_direct(client: TestClient) -> None:
    png = _sample("sample_image.png")
    resized = client.post(
        "/api/v1/convert",
        files={"file": ("sample_image.png", png)},
        data={"target_format": "jpeg", "quality": "85", "max_dimension": "160"},
    )
    assert resized.status_code == 200, resized.text
    with Image.open(io.BytesIO(client.get(resized.json()["download_url"]).content)) as img:
        assert img.format == "JPEG"
        assert img.size == (160, 100)
        assert img.mode == "RGB"
        assert img.getpixel((2, 2)) == (255, 255, 255)

    direct = client.post(
        "/api/v1/convert",
        files={"file": ("sample_image.png", png)},
        data={"target_format": "jpeg", "direct": "true"},
    )
    assert direct.status_code == 200
    assert direct.headers["content-type"] == "image/jpeg"
    assert direct.headers["x-content-type-options"] == "nosniff"
    assert 'filename="sample_image.jpg"' in direct.headers["content-disposition"]

    for name, data, target, expected in [
        ("photo.heic", _img_bytes("HEIC"), "avif", "AVIF"),
        ("photo.heic", _img_bytes("HEIC"), "jpeg", "JPEG"),
        ("bitmap.bmp", _img_bytes("BMP"), "webp", "WEBP"),
        ("sample_photo.jpg", _sample("sample_photo.jpg"), "png", "PNG"),
    ]:
        resp = client.post(
            "/api/v1/convert", files={"file": (name, data)}, data={"target_format": target}
        )
        assert resp.status_code == 200, resp.text
        with Image.open(io.BytesIO(client.get(resp.json()["download_url"]).content)) as out:
            assert out.format == expected

    img_pdf = client.post(
        "/api/v1/convert",
        files={"file": ("sample_photo.jpg", _sample("sample_photo.jpg"))},
        data={"target_format": "pdf"},
    )
    assert len(PdfReader(io.BytesIO(client.get(img_pdf.json()["download_url"]).content)).pages) == 1


def test_direct_download_preserves_unicode_filename(client: TestClient) -> None:
    response = client.post(
        "/api/v1/convert",
        files={"file": ("отчёт.png", _sample("sample_image.png"))},
        data={"target_format": "jpeg", "direct": "true"},
    )
    assert response.status_code == 200
    assert unquote(response.headers["content-disposition"]).endswith("отчёт.jpg")
    with Image.open(io.BytesIO(response.content)) as img:
        assert img.format == "JPEG"


@pytest.mark.parametrize("stem", ["я" * 126, "x" * 180])
def test_long_filename_keeps_extension_on_download(client: TestClient, stem: str) -> None:
    response = client.post(
        "/api/v1/convert",
        files={"file": (f"{stem}.png", _sample("sample_image.png"))},
        data={"target_format": "jpeg"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["filename"].endswith(".jpg")
    downloaded = client.get(result["download_url"])
    assert result["filename"] in unquote(downloaded.headers["content-disposition"])
    with Image.open(io.BytesIO(downloaded.content)) as img:
        assert img.format == "JPEG"


def test_openapi_declares_binary_downloads(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    download = paths["/api/v1/files/{file_id}"]["get"]["responses"]["200"]["content"]
    convert = paths["/api/v1/convert"]["post"]["responses"]["200"]["content"]
    assert "application/json" not in download
    assert "application/json" in convert
    for content in (download, convert):
        assert content["application/octet-stream"]["schema"]["format"] == "binary"


def test_audio_video_conversion_uses_local_ffmpeg(client: TestClient, tmp_path: Path) -> None:
    audio, video = _media_sample(tmp_path)
    audio_out = client.post(
        "/api/v1/convert",
        files={"file": ("tone.wav", audio)},
        data={"target_format": "mp3", "quality": "80"},
    )
    assert audio_out.status_code == 200, audio_out.text
    assert audio_out.json()["source_format"] == "wav"
    assert audio_out.json()["media_type"] == "audio/mpeg"
    assert client.get(audio_out.json()["download_url"]).content[:3] == b"ID3"

    video_out = client.post(
        "/api/v1/convert",
        files={"file": ("clip.mp4", video)},
        data={"target_format": "webm", "quality": "75"},
    )
    assert video_out.status_code == 200, video_out.text
    assert video_out.json()["source_format"] == "mp4"
    assert video_out.json()["target_format"] == "webm"
    assert client.get(video_out.json()["download_url"]).content[:4] == b"\x1aE\xdf\xa3"

    extracted = client.post(
        "/api/v1/convert",
        files={"file": ("clip.mp4", video)},
        data={"target_format": "flac"},
    )
    assert extracted.status_code == 200, extracted.text
    assert extracted.json()["media_type"] == "audio/flac"
    assert client.get(extracted.json()["download_url"]).content[:4] == b"fLaC"


def test_media_copy_never_silently_transcodes(client: TestClient, tmp_path: Path) -> None:
    audio, _ = _media_sample(tmp_path)
    response = client.post(
        "/api/v1/convert?lang=ru",
        files={"file": ("source.wav", audio)},
        data={"target_format": "opus", "stream_copy": "true"},
    )
    assert response.status_code == 400
    assert response.json()["error"] == "media_copy_incompatible"
    assert "несовместимы с OPUS" in response.json()["detail"]


def test_rejects_invalid_and_incompatible_inputs(client: TestClient) -> None:
    for name, content in [
        ("unsupported.bin", _sample("unsupported.bin")),
        ("fake.docx", b"not docx"),
    ]:
        resp = client.post(
            "/api/v1/convert", files={"file": (name, content)}, data={"target_format": "pdf"}
        )
        assert resp.status_code == 415
        assert resp.json()["error"] == "unsupported_format"

    for name, content, target in [
        ("sample_image.png", _sample("sample_image.png"), "docx"),
        ("sample_image.png", _sample("sample_image.png"), "png"),
        ("sample_document.docx", _sample("sample_document.docx"), "jpeg"),
    ]:
        resp = client.post(
            "/api/v1/convert", files={"file": (name, content)}, data={"target_format": target}
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_conversion"


def test_batch_all_archive_formats_and_rejects_unknown(client: TestClient, tmp_path: Path) -> None:
    expected_archives = ("zip", "7z", "tar.zst", "tar.xz", "tar.lz4", "tar.gz", "tar.bz2", "tar")
    assert tuple(client.get("/api/v1/formats").json()["archive_formats"]) == expected_archives

    files = [
        ("files", ("sample_image.png", _sample("sample_image.png"))),
        ("files", ("sample_photo.jpg", _sample("sample_photo.jpg"))),
    ]
    commands = {
        "tar.zst": ["tar", "--zstd", "-tf"],
        "7z": ["7z", "l"],
        "tar.xz": ["tar", "-Jtf"],
        "tar.gz": ["tar", "-ztf"],
        "tar.bz2": ["tar", "-jtf"],
        "tar.lz4": ["tar", "-I", "lz4", "-tf"],
        "tar": ["tar", "-tf"],
    }
    for fmt in expected_archives:
        resp = client.post(
            "/api/v1/convert/batch",
            files=files,
            data={"target_format": "webp", "archive_format": fmt},
        )
        assert resp.status_code == 200, f"{fmt}: {resp.text}"
        arc = tmp_path / f"batch.{fmt}"
        arc.write_bytes(client.get(resp.json()["download_url"]).content)
        if fmt == "zip":
            with zipfile.ZipFile(arc) as zf:
                out = "\n".join(zf.namelist())
                with Image.open(io.BytesIO(zf.read("sample_image.webp"))) as img:
                    assert img.format == "WEBP"
        else:
            out = subprocess.run(
                [*commands[fmt], str(arc)],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            ).stdout
        assert "sample_image.webp" in out
        assert "sample_photo.webp" in out

    bad_resp = client.post(
        "/api/v1/convert/batch",
        files=files,
        data={"target_format": "webp", "archive_format": "rar"},
    )
    assert bad_resp.status_code == 422


def test_pdf_merge_images_split_and_compress(client: TestClient, tmp_path: Path) -> None:
    part1 = _sample("part_1.pdf")
    part2 = _sample("part_2.pdf")
    merged = client.post(
        "/api/v1/pdf/merge",
        files=[
            ("files", ("p1.pdf", part1)),
            ("files", ("p2.pdf", part2)),
            ("files", ("p3.pdf", part1)),
        ],
        data={"output_name": "three.pdf"},
    )
    assert merged.status_code == 200
    assert merged.json()["extra"]["page_count"] == 3
    three_bytes = client.get(merged.json()["download_url"]).content
    assert client.post("/api/v1/pdf/merge", files=[("files", ("p1.pdf", part1))]).status_code == 400

    from_imgs = client.post(
        "/api/v1/pdf/from-images",
        files=[
            ("files", ("a.png", _sample("sample_image.png"))),
            ("files", ("b.jpg", _sample("sample_photo.jpg"))),
        ],
        data={"output_name": "gallery.pdf", "max_dimension": "200"},
    )
    assert from_imgs.status_code == 200
    assert from_imgs.json()["extra"]["page_count"] == 2
    from_imgs_dl = client.get(from_imgs.json()["download_url"])
    assert from_imgs_dl.status_code == 200
    assert len(PdfReader(io.BytesIO(from_imgs_dl.content)).pages) == 2

    rendered = client.post(
        "/api/v1/pdf/to-images",
        files={"file": ("three.pdf", three_bytes)},
        data={"target_format": "jpeg", "pages": "1", "quality": "82"},
    )
    assert rendered.status_code == 200, rendered.text
    assert rendered.json()["media_type"] == "image/jpeg"
    with Image.open(io.BytesIO(client.get(rendered.json()["download_url"]).content)) as image:
        assert image.format == "JPEG"
        assert image.width > 100

    rendered_all = client.post(
        "/api/v1/pdf/to-images",
        files={"file": ("three.pdf", three_bytes)},
        data={"target_format": "png", "archive_format": "zip"},
    )
    assert rendered_all.status_code == 200, rendered_all.text
    with zipfile.ZipFile(
        io.BytesIO(client.get(rendered_all.json()["download_url"]).content)
    ) as archive:
        assert archive.namelist() == [
            "three_page_001.png",
            "three_page_002.png",
            "three_page_003.png",
        ]

    rng = client.post(
        "/api/v1/pdf/split", files={"file": ("three.pdf", three_bytes)}, data={"pages": "1,3"}
    )
    assert len(PdfReader(io.BytesIO(client.get(rng.json()["download_url"]).content)).pages) == 2

    split_all = client.post(
        "/api/v1/pdf/split",
        files={"file": ("three.pdf", three_bytes)},
        data={"archive_format": "tar.zst"},
    )
    arc = tmp_path / "split.tar.zst"
    arc.write_bytes(client.get(split_all.json()["download_url"]).content)
    listed = subprocess.run(
        ["tar", "--zstd", "-tf", str(arc)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout
    assert "three_page_001.pdf" in listed
    assert "three_page_003.pdf" in listed

    bad = client.post(
        "/api/v1/pdf/split", files={"file": ("three.pdf", three_bytes)}, data={"pages": "99"}
    )
    assert bad.status_code == 400
    assert bad.json()["error"] == "invalid_page_range"

    comp = client.post(
        "/api/v1/pdf/compress", files={"file": ("part_1.pdf", part1)}, data={"preset": "ebook"}
    )
    assert comp.status_code == 200
    assert comp.json()["extra"]["preset"] == "ebook"
    assert len(PdfReader(io.BytesIO(client.get(comp.json()["download_url"]).content)).pages) == 1


def test_storage_ttl_corrupted_meta_and_safe_ids(tmp_path: Path) -> None:
    storage_dir = tmp_path / "ttl"
    app = create_app(Settings(storage_dir=storage_dir, file_ttl_seconds=1))
    with TestClient(app) as ttl_client:
        resp = ttl_client.post(
            "/api/v1/convert",
            files={"file": ("-weird.png", _sample("sample_image.png"))},
            data={"target_format": "webp"},
        )
        assert resp.status_code == 200
        assert not resp.json()["filename"].startswith("-")
        time.sleep(1.15)
        expired = ttl_client.get(resp.json()["download_url"])
        assert expired.status_code == 404
        assert expired.json()["error"] == "file_expired"

        bad_id = "a" * 32
        bad_dir = storage_dir / bad_id
        bad_dir.mkdir(parents=True)
        (bad_dir / "meta.json").write_text("{broken", encoding="utf-8")
        assert ttl_client.get(f"/api/v1/files/{bad_id}").status_code == 404
        assert not bad_dir.exists()
        assert ttl_client.get("/api/v1/files/not-valid").status_code == 404
        assert ttl_client.get("/api/v1/files/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_i18n_env_query_and_accept_language(client: TestClient, tmp_path: Path) -> None:
    invalid = _sample("unsupported.bin")
    for path, headers, expected in [
        ("/api/v1/convert", {}, "en"),
        ("/api/v1/convert?lang=ru", {}, "ru"),
        ("/api/v1/convert", {"Accept-Language": "en;q=0.3, ru;q=0.9"}, "ru"),
        ("/api/v1/convert", {"Accept-Language": "en;q=0, ru"}, "ru"),
        ("/api/v1/convert?lang=xx", {}, "en"),
    ]:
        resp = client.post(
            path, headers=headers, files={"file": ("u.bin", invalid)}, data={"target_format": "pdf"}
        )
        assert resp.status_code == 415
        body = resp.json()
        assert body["error"] == "unsupported_format"
        assert body["locale"] == expected
        assert body["detail"]

    ru_app = create_app(Settings(storage_dir=tmp_path / "ru", default_locale="ru"))
    with TestClient(ru_app) as ru_client:
        ru_resp = ru_client.post(
            "/api/v1/convert", files={"file": ("u.bin", invalid)}, data={"target_format": "pdf"}
        )
        assert ru_resp.json()["locale"] == "ru"
        i18n_data = ru_client.get("/api/v1/i18n").json()
        assert i18n_data["locale"] == "ru"
        assert i18n_data["locale_labels"]["en"] == "🇺🇸 English"
        assert i18n_data["locale_labels"]["ru"] == "🇷🇺 Русский"


def test_swagger_and_static_ui_clean(client: TestClient) -> None:
    html = client.get("/")
    css = client.get("/static/styles.css")
    js = client.get("/static/app.js")
    assert html.status_code == 200
    assert css.status_code == 200
    assert js.status_code == 200
    for url in ("/docs", "/redoc"):
        response = client.get(url)
        assert response.status_code == 200
        assert "/static-offline-docs/" in response.text
        assert "https://" not in response.text
        assert "img-src 'self' data: blob:;" in response.headers["content-security-policy"]
    assert "style=" not in html.text
    assert "<style" not in html.text.lower()
    assert ".style." not in js.text
    assert "@font-face" not in css.text.lower()
    assert "fonts.googleapis" not in css.text.lower()
    schema = client.get("/openapi.json").json()
    assert "ErrorResponse" in schema["components"]["schemas"]
    assert {"convert", "pdf", "files", "system"} <= {tag["name"] for tag in schema["tags"]}


def test_inspection_and_export_of_16_bit_scan(client: TestClient) -> None:
    scan = io.BytesIO()
    Image.new("I;16", (1600, 2400), 40000).save(scan, "PNG")
    files = {"file": ("scan.png", scan.getvalue())}
    info = client.post("/api/v1/inspect", files=files).json()
    assert info["height"] == 2400 and info["thumbnail"].startswith("data:image/png;")
    response = client.post(
        "/api/v1/convert",
        files=files,
        data={"target_format": "tiff", "max_dimension": "256", "direct": "true"},
    )
    assert response.status_code == 200
    with Image.open(io.BytesIO(response.content)) as image:
        assert image.height == 256 and image.getpixel((0, 0)) == 40000


@pytest.mark.parametrize("pages", ["²", "9" * 4301])
def test_bad_page_number_returns_domain_error(client: TestClient, pages: str) -> None:
    response = client.post(
        "/api/v1/pdf/split",
        files={"file": ("part.pdf", _sample("part_1.pdf"))},
        data={"pages": pages},
    )
    assert response.status_code == 400 and response.json()["error"] == "invalid_page_range"


def test_empty_pdf_cannot_produce_empty_archive(client: TestClient) -> None:
    blank = io.BytesIO()
    PdfWriter().write(blank)
    response = client.post("/api/v1/pdf/split", files={"file": ("blank.pdf", blank.getvalue())})
    assert response.status_code == 415 and response.json()["error"] == "pdf_corrupted"


def test_oversized_upload_returns_413(tmp_path: Path) -> None:
    app = create_app(Settings(storage_dir=tmp_path / "small", max_file_size_bytes=1024))
    with TestClient(app) as limited_client:
        response = limited_client.post(
            "/api/v1/convert",
            files={"file": ("big.png", b"x" * 1025)},
            data={"target_format": "jpeg"},
        )
    assert response.status_code == 413
    assert response.json()["error"] == "file_too_large"


@pytest.mark.parametrize(
    ("endpoint", "filename", "content", "extra_data", "expected_error"),
    [
        (
            "/api/v1/convert/batch",
            "img.png",
            _sample("sample_image.png"),
            {"target_format": "webp"},
            "batch_too_many",
        ),
        (
            "/api/v1/pdf/merge",
            "part.pdf",
            _sample("part_1.pdf"),
            {},
            "merge_too_many",
        ),
        (
            "/api/v1/pdf/from-images",
            "img.png",
            _sample("sample_image.png"),
            {},
            "images_to_pdf_too_many",
        ),
    ],
)
def test_exceeding_max_batch_files_returns_400(
    tmp_path: Path,
    endpoint: str,
    filename: str,
    content: bytes,
    extra_data: dict[str, str],
    expected_error: str,
) -> None:
    app = create_app(Settings(storage_dir=tmp_path / "batch", max_batch_files=2))
    files = [("files", (f"{i}_{filename}", content)) for i in range(3)]
    with TestClient(app) as limited_client:
        response = limited_client.post(endpoint, files=files, data=extra_data)
    assert response.status_code == 400
    assert response.json()["error"] == expected_error


def test_path_traversal_filename_is_sanitized(tmp_path: Path) -> None:
    storage_dir = tmp_path / "storage"
    app = create_app(Settings(storage_dir=storage_dir))
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/convert",
            files={"file": ("../../evil.png", _sample("sample_image.png"))},
            data={"target_format": "jpeg"},
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert ".." not in result["filename"]
    assert "/" not in result["filename"]
    stored_path = (storage_dir / result["file_id"] / result["filename"]).resolve()
    assert stored_path.is_file()
    assert stored_path.is_relative_to(storage_dir.resolve())


@pytest.mark.parametrize(
    ("endpoint", "extra_data"),
    [
        ("/api/v1/pdf/merge", {}),
        ("/api/v1/pdf/compress", {"preset": "ebook"}),
        ("/api/v1/pdf/to-images", {"target_format": "png"}),
    ],
)
def test_corrupted_pdf_returns_415(
    client: TestClient, endpoint: str, extra_data: dict[str, str]
) -> None:
    broken = b"%PDF-1.4\ntruncated"
    if endpoint == "/api/v1/pdf/merge":
        files = [("files", ("broken.pdf", broken)), ("files", ("ok.pdf", _sample("part_1.pdf")))]
    else:
        files = [("file", ("broken.pdf", broken))]
    response = client.post(endpoint, files=files, data=extra_data)
    assert response.status_code == 415
    assert response.json()["error"] == "pdf_corrupted"


def test_duplicate_filenames_in_batch_produce_distinct_entries(client: TestClient) -> None:
    png = _sample("sample_image.png")
    response = client.post(
        "/api/v1/convert/batch",
        files=[("files", ("sample_image.png", png)), ("files", ("sample_image.png", png))],
        data={"target_format": "webp", "archive_format": "zip"},
    )
    assert response.status_code == 200, response.text
    dl = client.get(response.json()["download_url"])
    assert dl.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        names = zf.namelist()
    assert len(names) == 2
    assert len(set(names)) == 2


def test_artifact_meta_and_delete_lifecycle(client: TestClient) -> None:
    created = client.post(
        "/api/v1/convert",
        files={"file": ("sample_image.png", _sample("sample_image.png"))},
        data={"target_format": "jpeg"},
    )
    assert created.status_code == 200, created.text
    artifact = created.json()

    meta = client.get(artifact["meta_url"])
    assert meta.status_code == 200
    assert meta.json()["file_id"] == artifact["file_id"]
    assert meta.json()["filename"] == artifact["filename"]

    deleted = client.delete(artifact["download_url"])
    assert deleted.status_code == 204
    assert client.get(artifact["download_url"]).status_code == 404
    assert client.get(artifact["meta_url"]).status_code == 404
    assert client.delete(artifact["download_url"]).status_code == 404


def _mono_wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 48_000, 0, "NONE", ""))
        wav.writeframes(bytes(24_000))
    return buf.getvalue()


@pytest.mark.parametrize(("target_format", "quality"), [("ogg", "90"), ("opus", "95")])
def test_mono_high_quality_clamps_instead_of_failing(
    client: TestClient, target_format: str, quality: str
) -> None:
    response = client.post(
        "/api/v1/convert",
        files={"file": ("mono.wav", _mono_wav_bytes())},
        data={"target_format": target_format, "quality": quality},
    )
    assert response.status_code == 200, response.text
    assert response.json()["target_format"] == target_format


def test_pdf_to_images_rejects_over_page_cap(client: TestClient) -> None:
    writer = PdfWriter()
    for _ in range(101):
        writer.add_blank_page(width=72, height=72)
    buf = io.BytesIO()
    writer.write(buf)
    response = client.post(
        "/api/v1/pdf/to-images",
        files={"file": ("many.pdf", buf.getvalue())},
        data={"target_format": "png"},
    )
    assert response.status_code == 400
    assert response.json()["error"] == "pdf_too_many_pages"


def test_cleanup_expired_removes_expired_and_stale_staging(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "store", ttl_seconds=1)
    src = tmp_path / "src.bin"
    src.write_bytes(b"ok")

    expired = store.save_file(src, "expired.bin", "application/octet-stream", "bin", "bin", -1)
    valid = store.save_file(src, "valid.bin", "application/octet-stream", "bin", "bin", 60)

    stale_staging = store.root / ".saving-stale"
    stale_staging.mkdir()
    old_ts = time.time() - 360
    os.utime(stale_staging, (old_ts, old_ts))

    fresh_staging = store.root / ".saving-fresh"
    fresh_staging.mkdir()

    removed = store.cleanup_expired()
    assert removed == 2
    assert not (store.root / expired.file_id).exists()
    assert not stale_staging.exists()
    assert (store.root / valid.file_id).is_dir()
    assert fresh_staging.is_dir()


@pytest.mark.parametrize(
    ("endpoint", "field", "extra_data"),
    [
        ("/api/v1/inspect", "file", {}),
        ("/api/v1/convert/batch", "files", {"target_format": "webp"}),
    ],
)
def test_oversized_upload_other_endpoints_return_413(
    tmp_path: Path, endpoint: str, field: str, extra_data: dict[str, str]
) -> None:
    app = create_app(Settings(storage_dir=tmp_path / "small", max_file_size_bytes=1024))
    with TestClient(app) as limited_client:
        response = limited_client.post(
            endpoint,
            files={field: ("big.png", b"x" * 1025)},
            data=extra_data,
        )
    assert response.status_code == 413
    assert response.json()["error"] == "file_too_large"


def test_pdf_merge_output_name_traversal_is_sanitized(tmp_path: Path) -> None:
    storage_dir = tmp_path / "storage"
    app = create_app(Settings(storage_dir=storage_dir))
    part = _sample("part_1.pdf")
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/pdf/merge",
            files=[("files", ("p1.pdf", part)), ("files", ("p2.pdf", part))],
            data={"output_name": "../../evil.pdf"},
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert ".." not in result["filename"]
    assert "/" not in result["filename"]
    stored_path = (storage_dir / result["file_id"] / result["filename"]).resolve()
    assert stored_path.is_file()
    assert stored_path.is_relative_to(storage_dir.resolve())


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("broken.wav", b"RIFF\x10\x00\x00\x00WAVEfmt "),
        ("broken.mp3", b"ID3\x03\x00\x00\x00\x00\x00\x00garbage"),
    ],
)
def test_corrupted_media_returns_client_error(
    client: TestClient, filename: str, content: bytes
) -> None:
    response = client.post(
        "/api/v1/convert",
        files={"file": (filename, content)},
        data={"target_format": "flac"},
    )
    assert response.status_code in {400, 415, 422}
    assert "error" in response.json()
