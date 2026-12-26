"""Verify that the queue describes actual inputs, including renamed files."""

import base64
import subprocess
from io import BytesIO
from pathlib import Path

from PIL import Image

from file_converter.inspection import inspect_file
from file_converter.media import AUDIO_OUTPUT_FORMATS


def _thumbnail_size(data: object) -> tuple[int, int]:
    assert isinstance(data, str) and data.startswith("data:image/png;base64,")
    with Image.open(BytesIO(base64.b64decode(data.split(",", 1)[1]))) as image:
        image.load()
        return image.size


def test_preview_matches_oriented_image_dimensions(tmp_path: Path) -> None:
    photo = tmp_path / "photo.txt"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (800, 400)).save(photo, "JPEG", exif=exif)
    info = inspect_file(photo, photo.name, 1_000_000)
    assert (info["kind"], info["source_format"]) == ("image", "jpeg")
    assert (info["width"], info["height"]) == (400, 800)
    assert _thumbnail_size(info["thumbnail"]) == (180, 360)


def test_pdf_page_preview() -> None:
    path = Path(__file__).parents[1] / "samples" / "part_1.pdf"
    info = inspect_file(path, path.name, 1_000_000)
    assert info["kind"] == "pdf" and info["pages"] == 1
    assert max(_thumbnail_size(info["thumbnail"])) <= 360


def test_silent_video_has_no_audio_targets(tmp_path: Path) -> None:
    clip = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=128x80:d=0.1", clip],
        check=True,
        timeout=15,
    )
    info = inspect_file(clip, clip.name, 1_000_000)
    assert info["kind"] == "video" and not info["has_audio"]
    targets = info["targets"]
    assert isinstance(targets, list) and "mkv" in targets
    assert AUDIO_OUTPUT_FORMATS.isdisjoint(targets)
