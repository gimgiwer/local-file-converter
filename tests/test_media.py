"""Exercise the local codecs with silent PCM and a short, solid frame."""

from __future__ import annotations

import json
import subprocess
import wave
from pathlib import Path

import pytest
from PIL import Image

from file_converter.errors import ConverterError
from file_converter.media import convert_media, probe_media


@pytest.fixture()
def silence(tmp_path: Path) -> Path:
    path = tmp_path / "source.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, 48_000, 0, "NONE", ""))
        wav.writeframes(bytes(48_000))
    return path


def _ffmpeg(*args: str | Path) -> bytes:
    return subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", *args], timeout=15)


def _streams(path: Path) -> list[dict[str, str | int]]:
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,width,height,sample_rate,channels",
                "-of",
                "json",
                path,
            ],
            timeout=10,
        )
    )["streams"]


def test_opus_round_trip_ignores_filename(silence: Path, tmp_path: Path) -> None:
    encoded = tmp_path / "voice.opus"
    convert_media(silence, "wav", "opus", encoded, audio_bitrate=96)
    assert _streams(encoded) == [{"codec_name": "opus", "sample_rate": "48000", "channels": 2}]
    assert probe_media(encoded, "misleading.mp4") == "opus"
    decoded = tmp_path / "voice.flac"
    convert_media(encoded, "opus", "flac", decoded)
    assert _streams(decoded) == [{"codec_name": "flac", "sample_rate": "48000", "channels": 2}]


def test_video_extract_preserves_opus_packets(silence: Path, tmp_path: Path) -> None:
    source, result = tmp_path / "chat.webm", tmp_path / "chat.opus"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=gray:s=160x100:d=0.25",
        "-i",
        silence,
        "-c:v",
        "libvpx-vp9",
        "-c:a",
        "libopus",
        "-shortest",
        source,
    )
    assert probe_media(source, "chat.webm") == "webm"
    convert_media(source, "webm", "opus", result, stream_copy=True)
    stream = ("-map", "0:a:0", "-c:a", "copy", "-f", "data", "-")
    packets = _ffmpeg("-i", source, *stream)
    assert packets and _ffmpeg("-i", result, *stream) == packets


def test_stream_copy_rejects_wave_as_mp3(silence: Path, tmp_path: Path) -> None:
    with pytest.raises(ConverterError) as error:
        convert_media(silence, "wav", "mp3", tmp_path / "bad.mp3", stream_copy=True)
    assert error.value.code == "media_copy_incompatible"


def test_video_without_sound_has_no_audio_to_extract(tmp_path: Path) -> None:
    clip = tmp_path / "silent.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=gray:s=160x100:d=0.25", "-c:v", "libx264", clip)
    with pytest.raises(ConverterError) as error:
        convert_media(clip, "mp4", "opus", tmp_path / "missing.opus")
    assert error.value.code == "media_no_audio"


def test_video_resizes_and_uses_selected_codec(tmp_path: Path) -> None:
    clip, output = tmp_path / "silent.mp4", tmp_path / "small.mkv"
    _ffmpeg("-f", "lavfi", "-i", "color=gray:s=160x100:d=0.25", "-c:v", "libx264", clip)
    convert_media(clip, "mp4", "mkv", output, video_codec="vp9", max_dimension=96)
    assert _streams(output) == [{"codec_name": "vp9", "width": 96, "height": 60}]


def test_cover_art_does_not_make_audio_a_video(silence: Path, tmp_path: Path) -> None:
    cover, song = tmp_path / "cover.jpg", tmp_path / "silence.mp3"
    Image.new("RGB", (96, 64), "white").save(cover)
    _ffmpeg(
        "-i",
        silence,
        "-i",
        cover,
        "-map",
        "0:a",
        "-map",
        "1:v",
        "-c:v",
        "copy",
        "-c:a",
        "libmp3lame",
        "-disposition:v",
        "attached_pic",
        song,
    )
    assert len(_streams(song)) == 2
    assert probe_media(song, "misleading.mp4") == "mp3"


def test_probe_rejects_playlist_references(silence: Path, tmp_path: Path) -> None:
    playlist = tmp_path / "reference.mp3"
    playlist.write_text(f"ffconcat version 1.0\nfile '{silence.name}'\n")
    assert probe_media(playlist, playlist.name) is None


def test_trim_preserves_exact_pcm_samples(tmp_path: Path) -> None:
    source, result = tmp_path / "ramp.wav", tmp_path / "cut.wav"
    samples = b"".join(n.to_bytes(3, "little") for n in range(12000))
    with wave.open(str(source), "wb") as wav:
        wav.setparams((1, 3, 48000, 0, "NONE", ""))
        wav.writeframes(samples)
    convert_media(source, "wav", "wav", result, start_seconds=0.05, end_seconds=0.125)
    assert _ffmpeg("-i", result, "-f", "s24le", "-") == samples[2400 * 3 : 6000 * 3]


def test_resample_and_downmix(silence: Path, tmp_path: Path) -> None:
    result = tmp_path / "voice.flac"
    convert_media(silence, "wav", "flac", result, sample_rate=44100, audio_channels=1)
    assert _streams(result) == [{"codec_name": "flac", "sample_rate": "44100", "channels": 1}]


def test_flac_preserves_low_bits_of_full_width_pcm(tmp_path: Path) -> None:
    source, result = tmp_path / "full.wav", tmp_path / "full.flac"
    samples = bytes(range(256)) * 16
    with wave.open(str(source), "wb") as wav:
        wav.setparams((1, 4, 48000, 0, "NONE", ""))
        wav.writeframes(samples)
    convert_media(source, "wav", "flac", result)
    assert _ffmpeg("-i", result, "-f", "s32le", "-") == samples


def test_float_pcm_keeps_headroom(tmp_path: Path) -> None:
    source, result = tmp_path / "float.wav", tmp_path / "float.aiff"
    _ffmpeg("-f", "lavfi", "-i", "aevalsrc=1.25:d=0.1", "-c:a", "pcm_f32le", source)
    convert_media(source, "wav", "aiff", result)
    assert _ffmpeg("-i", result, "-f", "f32le", "-") == _ffmpeg("-i", source, "-f", "f32le", "-")


@pytest.mark.parametrize("start,end", [(0.01, 0.01), (0.25, None), (float("nan"), 0.1)])
def test_invalid_trim(silence: Path, tmp_path: Path, start: float, end: float | None) -> None:
    with pytest.raises(ConverterError) as error:
        convert_media(
            silence, "wav", "wav", tmp_path / "bad.wav", start_seconds=start, end_seconds=end
        )
    assert error.value.code == "media_invalid_trim"


def test_reject_copy_with_trim(silence: Path, tmp_path: Path) -> None:
    with pytest.raises(ConverterError) as error:
        convert_media(
            silence, "wav", "wav", tmp_path / "bad.wav", stream_copy=True, end_seconds=0.1
        )
    assert error.value.code == "media_copy_options"


def test_reject_unsupported_opus_rate(silence: Path, tmp_path: Path) -> None:
    with pytest.raises(ConverterError) as error:
        convert_media(silence, "wav", "opus", tmp_path / "bad.opus", sample_rate=44100)
    assert error.value.code == "media_invalid_sample_rate"


def test_wma_automatically_resamples_high_rate_audio(tmp_path: Path) -> None:
    source, result = tmp_path / "hires.wav", tmp_path / "voice.wma"
    with wave.open(str(source), "wb") as wav:
        wav.setparams((2, 3, 96000, 0, "NONE", ""))
        wav.writeframes(bytes(144000))
    convert_media(source, "wav", "wma", result)
    assert _streams(result)[0]["sample_rate"] == "48000"


@pytest.mark.parametrize("target,bitrate", [("opus", 320), ("ogg", 256)])
def test_reject_excessive_mono_bitrate(
    silence: Path, tmp_path: Path, target: str, bitrate: int
) -> None:
    with pytest.raises(ConverterError) as error:
        convert_media(
            silence,
            "wav",
            target,
            tmp_path / f"voice.{target}",
            audio_channels=1,
            audio_bitrate=bitrate,
        )
    assert error.value.code == "invalid_options"
