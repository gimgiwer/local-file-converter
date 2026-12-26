"""Environment-backed runtime settings (loads .env without overriding host env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    storage_dir: Path
    file_ttl_seconds: int = 1800
    cleanup_interval_seconds: int = 60
    max_file_size_bytes: int = 512 * 1024 * 1024
    max_batch_files: int = 20
    max_concurrent_jobs: int = 4
    max_image_pixels: int = 40_000_000
    soffice_timeout_seconds: int = 60
    default_locale: str = "en"


def _read_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum}, got {value}")
    return value


def load_settings() -> Settings:
    load_dotenv(override=False)
    storage_dir = Path(os.getenv("STORAGE_DIR", "./storage")).expanduser().resolve()
    max_file_size_mb = _read_int("MAX_FILE_SIZE_MB", 512, minimum=1)
    default_locale = os.getenv("DEFAULT_LOCALE", "en").strip().lower() or "en"
    return Settings(
        storage_dir=storage_dir,
        file_ttl_seconds=_read_int("FILE_TTL_SECONDS", 1800, minimum=1),
        cleanup_interval_seconds=_read_int("CLEANUP_INTERVAL_SECONDS", 60, minimum=1),
        max_file_size_bytes=max_file_size_mb * 1024 * 1024,
        max_batch_files=_read_int("MAX_BATCH_FILES", 20, minimum=1),
        max_concurrent_jobs=_read_int("MAX_CONCURRENT_JOBS", 4, minimum=1),
        max_image_pixels=_read_int("MAX_IMAGE_PIXELS", 40_000_000, minimum=10_000),
        soffice_timeout_seconds=_read_int("SOFFICE_TIMEOUT_SECONDS", 60, minimum=5),
        default_locale=default_locale,
    )
