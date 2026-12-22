"""Minimal invariant-focused tests for File Converter API."""

from __future__ import annotations

import io
import shutil
import subprocess
import time
import zipfile
from collections.abc import Generator
from pathlib import Path

import pillow_heif
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

from file_converter.config import Settings
from file_converter.main import create_app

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
            ["pdftotext", "-", "-"], input=dl.content, capture_output=True, check=True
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


def test_rejects_invalid_and_incompatible_inputs(client: TestClient) -> None:
    for name, content in [
        ("unsupported.txt", _sample("unsupported.txt")),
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
        else:
            out = subprocess.run(
                [*commands[fmt], str(arc)], capture_output=True, text=True, check=True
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
        ["tar", "--zstd", "-tf", str(arc)], capture_output=True, text=True, check=True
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
    txt = _sample("unsupported.txt")
    for path, headers, expected in [
        ("/api/v1/convert", {}, "en"),
        ("/api/v1/convert?lang=ru", {}, "ru"),
        ("/api/v1/convert", {"Accept-Language": "en;q=0.3, ru;q=0.9"}, "ru"),
        ("/api/v1/convert", {"Accept-Language": "en;q=0, ru"}, "ru"),
        ("/api/v1/convert?lang=xx", {}, "en"),
    ]:
        resp = client.post(
            path, headers=headers, files={"file": ("u.txt", txt)}, data={"target_format": "pdf"}
        )
        assert resp.status_code == 415
        assert resp.json()["locale"] == expected

    ru_app = create_app(Settings(storage_dir=tmp_path / "ru", default_locale="ru"))
    with TestClient(ru_app) as ru_client:
        ru_resp = ru_client.post(
            "/api/v1/convert", files={"file": ("u.txt", txt)}, data={"target_format": "pdf"}
        )
        assert ru_resp.json()["locale"] == "ru"
        i18n_data = ru_client.get("/api/v1/i18n").json()
        assert i18n_data["locale"] == "ru"
        assert i18n_data["locale_labels"]["en"] == "English"
        assert i18n_data["locale_labels"]["ru"] == "Русский"


def test_swagger_and_static_ui_clean(client: TestClient) -> None:
    html = client.get("/")
    css = client.get("/static/styles.css")
    js = client.get("/static/app.js")
    assert html.status_code == 200
    assert css.status_code == 200
    assert js.status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
    assert "style=" not in html.text
    assert "<style" not in html.text.lower()
    assert ".style." not in js.text
    assert "@font-face" not in css.text.lower()
    assert "fonts.googleapis" not in css.text.lower()
    schema = client.get("/openapi.json").json()
    assert "ErrorResponse" in schema["components"]["schemas"]
    assert {"convert", "pdf", "files", "system"} <= {tag["name"] for tag in schema["tags"]}
