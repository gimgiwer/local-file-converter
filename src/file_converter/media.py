"""Local audio and video conversion with FFmpeg."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from file_converter.errors import ConverterError

# FFmpeg may otherwise interpret an upload as a playlist or an external URL.
_AUDIO_DEMUXERS = {
    "wav",
    "w64",
    "mp3",
    "aac",
    "flac",
    "aiff",
    "ac3",
    "eac3",
    "dts",
    "amr",
    "ape",
    "caf",
    "dsf",
    "wv",
    "tta",
    "truehd",
    "au",
}
_VIDEO_DEMUXERS = {"mpeg", "avi", "flv", "dv", "mxf", "h264", "hevc", "nut"}
_DEMUXERS = _AUDIO_DEMUXERS | _VIDEO_DEMUXERS | {"asf", "mov", "ogg", "matroska", "mpegts"}
_INPUT = [
    "-v",
    "error",
    "-max_alloc",
    "268435456",
    "-max_streams",
    "64",
    "-protocol_whitelist",
    "fd",
    "-format_whitelist",
    ",".join(sorted(_DEMUXERS)),
    "-threads",
    "2",
    "-i",
    "fd:",
]
AUDIO_INPUT_FORMATS = frozenset(
    _AUDIO_DEMUXERS | {"mp2", "ogg", "opus", "m4a", "alac", "wma", "mka", "weba"}
)
VIDEO_INPUT_FORMATS = frozenset(
    _VIDEO_DEMUXERS | {"mp4", "mov", "3gp", "mkv", "webm", "ogv", "wmv", "ts"}
)
ALIASES = {
    "wave": "wav",
    "aif": "aiff",
    "aifc": "aiff",
    "oga": "ogg",
    "m4b": "m4a",
    "mpg": "mpeg",
    "vob": "mpeg",
    "m2ts": "ts",
    "mts": "ts",
    "m4v": "mp4",
    "3g2": "3gp",
    "qt": "mov",
    "f4v": "mp4",
    "h265": "hevc",
    "snd": "au",
}

_AUDIO_ENCODERS = {
    "mp3": "libmp3lame",
    "wav": "pcm_s16le",
    "flac": "flac",
    "ogg": "libvorbis",
    "opus": "libopus",
    "aac": "aac",
    "m4a": "aac",
    "alac": "alac",
    "aiff": "pcm_s16be",
    "wma": "wmav2",
    "wv": "wavpack",
    "ac3": "ac3",
    "eac3": "eac3",
}
_VIDEO_ENCODERS = {
    "h264": "libx264",
    "hevc": "libx265",
    "vp9": "libvpx-vp9",
    "av1": "libaom-av1",
    "mpeg4": "mpeg4",
    "gif": "gif",
}
_VIDEO_CODECS = {
    "mp4": ("h264", "hevc", "av1"),
    "webm": ("vp9", "av1"),
    "mkv": ("h264", "hevc", "vp9", "av1"),
    "mov": ("h264", "hevc"),
    "avi": ("mpeg4",),
    "ts": ("h264", "hevc"),
    "gif": ("gif",),
}
_VIDEO_AUDIO = {
    "webm": "opus",
    "mkv": "opus",
    "avi": "mp3",
    "ts": "aac",
    "mp4": "aac",
    "mov": "aac",
}
_BASE_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000)
_AAC_RATES = (*_BASE_RATES, 64000, 88200, 96000)
_RATES = (*_AAC_RATES, 176400, 192000)
_AUDIO_RATES = {
    # Opus always decodes at 48 kHz, regardless of encoder input rate.
    "opus": (48000,),
    "ac3": (32000, 44100, 48000),
    "eac3": (32000, 44100, 48000),
    "mp3": _BASE_RATES,
    "wma": _BASE_RATES,
    "aac": _AAC_RATES,
    "m4a": _AAC_RATES,
}
_MUXERS = {
    "aac": "adts",
    "alac": "ipod",
    "m4a": "ipod",
    "mkv": "matroska",
    "wma": "asf",
    "ts": "mpegts",
}
AUDIO_OUTPUT_FORMATS = frozenset(_AUDIO_ENCODERS)
VIDEO_OUTPUT_FORMATS = frozenset(_VIDEO_CODECS)
MEDIA_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "opus": "audio/ogg; codecs=opus",
    "aac": "audio/aac",
    "m4a": "audio/mp4",
    "alac": "audio/mp4",
    "aiff": "audio/aiff",
    "wma": "audio/x-ms-wma",
    "wv": "audio/wavpack",
    "ac3": "audio/ac3",
    "eac3": "audio/eac3",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mkv": "video/x-matroska",
    "mov": "video/quicktime",
    "avi": "video/x-msvideo",
    "ts": "video/mp2t",
    "gif": "image/gif",
}


_MONO_MAX_BITRATE = {"opus": 256, "ogg": 192}
_encoders_cache: frozenset[str] | None = None


def _encoders() -> frozenset[str]:
    global _encoders_cache
    if _encoders_cache is not None:
        return _encoders_cache
    try:
        table = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-encoders"], text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    parsed = frozenset(row.split()[1] for row in table.splitlines() if row.startswith((" A", " V")))
    if parsed:
        _encoders_cache = parsed
    return parsed


def available_video_codecs() -> dict[str, list[str]]:
    return {
        target: [codec for codec in codecs if _VIDEO_ENCODERS[codec] in _encoders()]
        for target, codecs in _VIDEO_CODECS.items()
    }


def available_sample_rates() -> dict[str, tuple[int, ...]]:
    return {
        target: _AUDIO_RATES.get(_VIDEO_AUDIO.get(target, target), _RATES)
        for target in sorted(AUDIO_OUTPUT_FORMATS | _VIDEO_AUDIO.keys())
    }


def allowed_targets(source: str) -> set[str]:
    if source not in AUDIO_INPUT_FORMATS | VIDEO_INPUT_FORMATS:
        return set()
    targets = {fmt for fmt, codec in _AUDIO_ENCODERS.items() if codec in _encoders()}
    if source in VIDEO_INPUT_FORMATS:
        targets.update(fmt for fmt, codecs in available_video_codecs().items() if codecs)
    return targets


class _Stream(BaseModel):
    index: int
    codec_type: str
    codec_name: str = ""
    disposition: dict[str, int] = {}
    width: int = 0
    height: int = 0
    sample_rate: int = 0
    channels: int = 0
    bits_per_sample: int = 0
    bits_per_raw_sample: int = 0
    pix_fmt: str = ""


@dataclass(frozen=True)
class _Media:
    source: str
    audio: _Stream | None
    video: _Stream | None
    duration: float | None

    def copy_targets(self) -> set[str]:
        audio = self.audio.codec_name if self.audio else ""
        video = self.video.codec_name if self.video else ""
        targets = {
            "aac": {"aac", "m4a"},
            "vorbis": {"ogg"},
            "opus": {"opus"},
            "wavpack": {"wv"},
            "wmav2": {"wma"},
            "wmav1": {"wma"},
        }.get(audio, {audio} & AUDIO_OUTPUT_FORMATS)
        if audio.startswith("pcm_"):
            targets.add("wav" if audio.endswith("le") else "aiff")
        if video:
            targets.add("mkv")
            if video in {"vp8", "vp9", "av1"} and audio in {"", "opus", "vorbis"}:
                targets.add("webm")
            if audio in {"", "aac", "mp3", "ac3", "eac3"}:
                if video in {"h264", "hevc", "mpeg4", "av1", "vp9"}:
                    targets.add("mp4")
                if video in {"h264", "hevc", "mpeg4", "prores"}:
                    targets.add("mov")
                if video in {"h264", "hevc", "mpeg2video"}:
                    targets.add("ts")
                if video in {"mpeg4", "mjpeg"} and audio in {"", "mp3"}:
                    targets.add("avi")
        return targets


def _probe(path: Path, filename: str) -> _Media | None:
    entries = (
        "format=format_name,duration:format_tags=major_brand:"
        "stream=index,codec_type,codec_name,width,height,sample_rate,channels,"
        "bits_per_sample,bits_per_raw_sample,pix_fmt:stream_disposition=attached_pic,default"
    )
    try:
        # ffprobe inherits the kernel offset, outside Python's read-ahead buffer.
        with path.open("rb", buffering=0) as file:
            header = file.read(128)
            file.seek(0)
            output = subprocess.run(
                ["ffprobe", "-show_entries", entries, "-of", "json", *_INPUT],
                stdin=file,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=True,
            )
    except FileNotFoundError as exc:
        if Path(filename).suffix.lower()[1:] in AUDIO_INPUT_FORMATS | VIDEO_INPUT_FORMATS:
            raise ConverterError(503, "ffprobe_missing") from exc
        return None
    except subprocess.TimeoutExpired as exc:
        raise ConverterError(504, "ffmpeg_timeout", {"timeout_seconds": 15}) from exc
    except subprocess.CalledProcessError:
        return None
    try:
        data = json.loads(output.stdout)
        info = data["format"]
        fmt = info["format_name"].split(",")[0]
        streams = [_Stream.model_validate(item) for item in data["streams"]]
        duration = float(info["duration"]) if "duration" in info else None
    except (ValueError, KeyError, TypeError):
        return None
    streams.sort(key=lambda s: s.disposition.get("default", 0), reverse=True)
    audio = next((s for s in streams if s.codec_type == "audio" and s.channels), None)
    video = next(
        (
            s
            for s in streams
            if s.codec_type == "video"
            and s.width
            and s.height
            and not s.disposition.get("attached_pic")
        ),
        None,
    )
    if not (video or audio):
        return None
    if fmt == "mov":
        brand = info.get("tags", {}).get("major_brand", "").strip().lower()
        if brand in {"avif", "avis", "heic", "heix", "mif1"}:
            return None
        if not video:
            fmt = "alac" if audio and audio.codec_name == "alac" else "m4a"
        else:
            fmt = "mov" if brand == "qt" else "3gp" if brand.startswith("3g") else "mp4"
    elif fmt == "matroska":
        if b"\x42\x82\x84webm" in header:
            fmt = "webm" if video else "weba"
        else:
            fmt = "mkv" if video else "mka"
    elif fmt == "ogg":
        fmt = "ogv" if video else "opus" if audio and audio.codec_name == "opus" else "ogg"
    elif fmt == "asf":
        fmt = "wmv" if video else "wma"
    elif fmt == "mpegts":
        fmt = "ts"
    elif fmt == "mp3" and audio and audio.codec_name == "mp2":
        fmt = "mp2"
    return _Media(fmt, audio, video, duration)


def probe_media(path: Path, filename: str) -> str | None:
    media = _probe(path, filename)
    return media.source if media else None


def inspect_media(path: Path, filename: str) -> dict[str, object] | None:
    media = _probe(path, filename)
    if not media:
        return None
    audio, video = media.audio, media.video
    return {
        "source_format": media.source,
        "duration": media.duration,
        "has_audio": bool(audio),
        "has_video": bool(video),
        "audio_codec": audio.codec_name if audio else None,
        "video_codec": video.codec_name if video else None,
        "width": video.width if video else None,
        "height": video.height if video else None,
        "sample_rate": audio.sample_rate if audio else None,
        "channels": audio.channels if audio else None,
        "copy_targets": sorted(media.copy_targets()),
    }


def _audio_args(target: str, stream: _Stream, bitrate: int | None) -> list[str]:
    depth = stream.bits_per_sample or stream.bits_per_raw_sample or 24
    if target in {"wav", "aiff"}:
        endian = "le" if target == "wav" else "be"
        if stream.codec_name.startswith("pcm_f") and depth in (32, 64):
            return ["-c:a", f"pcm_f{depth}{endian}"]
        bits = 16 if depth <= 16 else 24 if depth <= 24 else 32
        return ["-c:a", f"pcm_s{bits}{endian}"]
    args = ["-c:a", _AUDIO_ENCODERS[target]]
    if target == "flac" and depth >= 32:
        # Without explicit opt-in FFmpeg silently truncates 32-bit PCM to 24 bits.
        return [*args, "-bits_per_raw_sample", "32", "-strict:a", "experimental"]
    if target in {"flac", "wv", "alac"}:
        return args
    if target == "ogg" and not bitrate:
        return [*args, "-q:a", "7"]
    if target == "opus":
        args += ["-vbr", "on", "-compression_level", "10"]
    defaults = {"opus": 160, "mp3": 320, "wma": 192, "ac3": 320, "eac3": 320}
    return [*args, "-b:a", f"{bitrate or defaults.get(target, 256)}k"]


def _video_args(
    target: str, codec: str, quality: int, max_dimension: int | None, stream: _Stream
) -> list[str]:
    args = ["-c:v", _VIDEO_ENCODERS[codec], "-threads:v", "4"]
    if codec == "gif":
        max_dimension = max_dimension or 1280
    scale = "pad=ceil(iw/2)*2:ceil(ih/2)*2"
    if max_dimension:
        scale = (
            f"scale='min(iw,{max_dimension})':'min(ih,{max_dimension})':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
        )
    if codec == "gif":
        # Per-frame palettes keep the filter from buffering the whole clip.
        graph = (
            f"fps=15,{scale},split[a][b];[a]palettegen=stats_mode=single[p];[b][p]paletteuse=new=1"
        )
        return [*args, "-vf", graph]
    high_depth = stream.bits_per_raw_sample > 8 or "10" in stream.pix_fmt
    pixel_format = "yuv420p10le" if high_depth and codec in {"hevc", "vp9", "av1"} else "yuv420p"
    args += ["-vf", scale, "-pix_fmt", pixel_format]
    if codec == "mpeg4":
        return [*args, "-q:v", str(round(14 - 0.12 * quality))]
    crf = {"h264": (36, 14), "hevc": (39, 17), "vp9": (51, 20), "av1": (51, 20)}
    worst, best = crf[codec]
    args += ["-crf", str(round(worst - (worst - best) * quality / 100))]
    if codec == "hevc":
        args += ["-x265-params", "pools=4:frame-threads=2:log-level=error"]
        if target in {"mp4", "mov"}:
            args += ["-tag:v", "hvc1"]
    if codec == "vp9":
        args += ["-b:v", "0", "-cpu-used", "2", "-row-mt", "1"]
    if codec == "av1":
        args += ["-b:v", "0", "-cpu-used", "6", "-row-mt", "1"]
    return args


def convert_media(
    input_path: Path,
    source: str,
    target: str,
    output_path: Path,
    *,
    quality: int | None = None,
    max_dimension: int | None = None,
    timeout: int = 600,
    audio_bitrate: int | None = None,
    video_codec: str = "auto",
    stream_copy: bool = False,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    audio_channels: int | None = None,
    sample_rate: int | None = None,
) -> None:
    media = _probe(input_path, input_path.name)
    if not media or media.source != source:
        raise ConverterError(415, "unsupported_format", {"filename": input_path.name})
    params: dict[str, object] = {"target_format": target.upper()}
    video = media.video if target in VIDEO_OUTPUT_FORMATS else None
    audio = media.audio if target != "gif" else None
    if target in AUDIO_OUTPUT_FORMATS and not audio:
        raise ConverterError(400, "media_no_audio")
    if target in VIDEO_OUTPUT_FORMATS and not video:
        raise ConverterError(400, "media_no_video")
    codecs = available_video_codecs().get(target, [])
    edits = (
        quality,
        max_dimension,
        audio_bitrate,
        start_seconds,
        end_seconds,
        audio_channels,
        sample_rate,
    )
    if stream_copy and (video_codec != "auto" or any(value is not None for value in edits)):
        raise ConverterError(400, "media_copy_options")
    if stream_copy and target not in media.copy_targets():
        raise ConverterError(400, "media_copy_incompatible", params)
    if video_codec != "auto" and video_codec not in codecs:
        raise ConverterError(400, "media_invalid_codec", {**params, "video_codec": video_codec})
    if not video and max_dimension is not None:
        raise ConverterError(400, "invalid_options")
    if (audio_channels is not None or sample_rate is not None) and not audio:
        raise ConverterError(400, "invalid_options")
    if audio_channels not in (None, 1, 2):
        raise ConverterError(400, "invalid_options")
    if sample_rate is not None and sample_rate not in available_sample_rates().get(target, ()):
        raise ConverterError(
            400, "media_invalid_sample_rate", {**params, "sample_rate": sample_rate}
        )
    start = start_seconds or 0
    duration = media.duration or math.inf
    if not 0 <= start < duration or (
        end_seconds is not None
        and (not math.isfinite(end_seconds) or not start < end_seconds <= duration)
    ):
        raise ConverterError(400, "media_invalid_trim")
    channels = audio_channels or (audio.channels if audio else 0)
    if quality is not None:
        if target == "gif" or (not video and audio_bitrate is not None):
            raise ConverterError(400, "invalid_options")
        if not video:
            # Preserve the audio quality scale used by existing clients.
            audio_bitrate = 64 + round(quality * 2.56)
            if channels == 1 and target in _MONO_MAX_BITRATE:
                audio_bitrate = min(audio_bitrate, _MONO_MAX_BITRATE[target])
    if audio_bitrate is not None and (not audio or target in {"wav", "aiff", "flac", "wv", "alac"}):
        raise ConverterError(400, "invalid_options")

    args = [
        "ffmpeg",
        "-nostdin",
        "-n",
        "-abort_on",
        "empty_output",
        "-filter_threads",
        "2",
    ]
    if start:
        args += ["-ss", f"{start:.6f}"]
    args += _INPUT
    if end_seconds is not None:
        args += ["-t", f"{end_seconds - start:.6f}"]
    if video:
        args += ["-map", f"0:{video.index}"]
    if audio:
        args += ["-map", f"0:{audio.index}"]
    if stream_copy:
        args += ["-c", "copy"]
    else:
        if target not in allowed_targets(source):
            raise ConverterError(503, "ffmpeg_missing")
        if video:
            codec = codecs[0] if video_codec == "auto" else video_codec
            args += _video_args(target, codec, quality or 85, max_dimension, video)
        if audio:
            audio_target = _VIDEO_AUDIO.get(target, target)
            mono_max = _MONO_MAX_BITRATE.get(audio_target)
            if (
                channels == 1
                and audio_bitrate is not None
                and mono_max
                and audio_bitrate > mono_max
            ):
                raise ConverterError(400, "invalid_options")
            args += _audio_args(audio_target, audio, audio_bitrate)
            if audio_channels is not None:
                args += ["-ac", str(audio_channels)]
            if sample_rate is not None:
                args += ["-ar", str(sample_rate)]
            elif audio_target == "wma" and audio.sample_rate > 48000:
                # wmav2 does not advertise its sample rate limit to the resampler.
                args += ["-ar", "48000"]
    if target in {"mp4", "mov", "m4a", "alac"}:
        args += ["-movflags", "+faststart"]
    args += ["-f", _MUXERS.get(target, target), str(output_path.resolve())]
    try:
        with input_path.open("rb") as file:
            subprocess.run(
                args,
                stdin=file,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=True,
            )
    except FileNotFoundError as exc:
        raise ConverterError(503, "ffmpeg_missing") from exc
    except subprocess.TimeoutExpired as exc:
        raise ConverterError(504, "ffmpeg_timeout", {"timeout_seconds": timeout}) from exc
    except subprocess.CalledProcessError as exc:
        if stream_copy:
            raise ConverterError(400, "media_copy_incompatible", params) from exc
        raise ConverterError(422, "ffmpeg_failed", params) from exc
    if not output_path.is_file() or not output_path.stat().st_size:
        raise ConverterError(500, "ffmpeg_no_output")
