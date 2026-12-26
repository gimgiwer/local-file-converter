"""Image formats, pixel fidelity and input validation."""

import struct
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader

from file_converter.converters import (
    IMAGE_OUTPUT_FORMATS,
    convert_file,
    detect_file_format,
    images_to_pdf,
)
from file_converter.errors import ConverterError


@pytest.mark.parametrize("target", sorted(IMAGE_OUTPUT_FORMATS))
def test_image_roundtrip(tmp_path: Path, target: str) -> None:
    src = tmp_path / "source.bin"
    Image.new("RGB", (65, 33), "orange").save(src, "BMP" if target == "png" else "PNG")
    out, _, _, mime = convert_file(src, src.name, target, tmp_path)
    assert mime.startswith("image/")
    assert detect_file_format(out, "wrong.ext") == target
    with Image.open(out) as img:
        assert img.size == ((65, 65) if target == "ico" else (65, 33))
        assert img.convert("RGB").getpixel((32, 16)) == pytest.approx((255, 165, 0), abs=5)


def test_psd_composite(tmp_path: Path) -> None:
    # Single red pixel, RGB planes, no layers, resources or compression.
    src = tmp_path / "source.psd"
    header = struct.pack(">4sH6xHIIHH", b"8BPS", 1, 3, 1, 1, 8, 3)
    src.write_bytes(header + bytes(14) + b"\xff\x00\x00")
    out, _, source, _ = convert_file(src, src.name, "png", tmp_path)
    assert source == "psd"
    with Image.open(out) as img:
        assert img.getpixel((0, 0)) == (255, 0, 0)


def test_webp_lossless_preserves_hidden_colours(tmp_path: Path) -> None:
    src = tmp_path / "source.png"
    image = Image.new("RGBA", (16, 16), (39, 67, 125, 192))
    image.putpixel((0, 0), (11, 12, 13, 0))
    image.save(src)
    out, *_ = convert_file(src, src.name, "webp", tmp_path, lossless=True)
    with Image.open(out) as img:
        assert img.tobytes() == image.tobytes()


def test_lossless_rejects_lossy_quality(tmp_path: Path) -> None:
    src = tmp_path / "source.png"
    Image.new("RGB", (1, 1)).save(src)
    with pytest.raises(ConverterError, match="invalid_options"):
        convert_file(src, src.name, "webp", tmp_path, quality=30, lossless=True)


@pytest.mark.parametrize("target", ["tiff", "gif"])
def test_colour_key_transparency_survives_resize(tmp_path: Path, target: str) -> None:
    src = tmp_path / "source.png"
    img = Image.new("RGB", (100, 100), "black")
    img.paste("red", (50, 0, 100, 100))
    img.save(src, transparency=(0, 0, 0))
    out, *_ = convert_file(src, src.name, target, tmp_path, max_dimension=64)
    with Image.open(out) as result:
        rgba = result.convert("RGBA")
        assert rgba.getchannel("A").getpixel((0, 0)) == 0
        assert rgba.getpixel((63, 63)) == (255, 0, 0, 255)


def test_tiny_icon_has_transparent_padding(tmp_path: Path) -> None:
    src = tmp_path / "source.png"
    Image.new("RGB", (6, 2), "blue").save(src)
    out, *_ = convert_file(src, src.name, "ico", tmp_path)
    with Image.open(out) as img:
        assert img.size == (6, 6)
        assert img.getchannel("A").getpixel((0, 0)) == 0
        assert img.getpixel((0, 2)) == (0, 0, 255, 255)


def test_applies_exif_rotation_once(tmp_path: Path) -> None:
    src = tmp_path / "source.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (80, 40)).save(src, exif=exif)
    out, *_ = convert_file(src, src.name, "png", tmp_path)
    with Image.open(out) as img:
        assert img.size == (40, 80)
        assert 274 not in img.getexif()


def test_tiff_preserves_16_bit_greyscale(tmp_path: Path) -> None:
    src = tmp_path / "source.png"
    Image.new("I;16", (2, 2), 32768).save(src)
    out, *_ = convert_file(src, src.name, "tiff", tmp_path)
    with Image.open(out) as img:
        assert img.getpixel((0, 0)) == 32768


def test_pdf_embeds_exact_rgb_pages_in_order(tmp_path: Path) -> None:
    sources = []
    expected = []
    for index, colour in enumerate(("green", "red")):
        src = tmp_path / f"source{index}.png"
        img = Image.new("RGB", (17, 41), colour)
        img.putpixel((5, 5), (8, 9, 10))
        img.save(src)
        sources.append((src, src.name))
        expected.append(img.tobytes())
    dest = tmp_path / "result.pdf"
    images_to_pdf(sources, dest)
    for page, data in zip(PdfReader(dest).pages, expected, strict=True):
        embedded = page.images[0].image
        assert isinstance(embedded, Image.Image)
        assert embedded.tobytes() == data


def test_truncated_jpeg_is_client_error(tmp_path: Path) -> None:
    src = tmp_path / "source.jpg"
    Image.new("RGB", (100, 100)).save(src)
    src.write_bytes(src.read_bytes()[:-32])
    with pytest.raises(ConverterError, match="image_corrupted") as error:
        convert_file(src, src.name, "png", tmp_path)
    assert error.value.status_code == 415


def test_resize_does_not_bypass_pixel_limit(tmp_path: Path) -> None:
    src = tmp_path / "source.bmp"
    Image.new("RGB", (100, 100)).save(src)
    with pytest.raises(ConverterError, match="image_too_large"):
        convert_file(src, src.name, "tiff", tmp_path, max_dimension=64, max_image_pixels=9999)
