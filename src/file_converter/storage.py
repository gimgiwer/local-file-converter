"""Filesystem artifact storage with strict ID validation, atomic metadata, and TTL expiry."""

from __future__ import annotations

import re
import shutil
import tempfile
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field

from file_converter.errors import ConverterError

_FILE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_SAFE_NAME_RE = re.compile(r"[^0-9A-Za-z\u00C0-\u024F\u0400-\u04FF._-]+")


class ArtifactMeta(BaseModel):
    file_id: str
    filename: str
    media_type: str
    size_bytes: int
    source_format: str
    target_format: str
    created_at: datetime
    expires_at: datetime
    extra: dict[str, object] = Field(default_factory=dict)


def sanitize_filename(filename: str, fallback: str = "file") -> str:
    """Strip directory parts, unsafe chars, and leading dashes so CLI tools never misread flags."""
    normalized = unicodedata.normalize("NFC", Path(filename).name).strip()
    name = _SAFE_NAME_RE.sub("_", normalized).strip("._-") or fallback
    # Leave room for page numbers and duplicate suffixes under the filesystem byte limit.
    suffix = Path(name).suffix
    if len(suffix) > 16:
        suffix = ""
    stem = name.removesuffix(suffix).encode()[:180].decode(errors="ignore")
    return stem + suffix


def validate_file_id(file_id: str) -> str:
    if not _FILE_ID_RE.fullmatch(file_id):
        raise ConverterError(status_code=404, code="file_not_found")
    return file_id


def _read_meta(entry_dir: Path) -> ArtifactMeta | None:
    meta_path = entry_dir / "meta.json"
    if not meta_path.is_file():
        return None
    try:
        return ArtifactMeta.model_validate_json(meta_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


class ArtifactStore:
    def __init__(self, root: Path, ttl_seconds: int = 1800) -> None:
        self.root = root
        self.ttl_seconds = ttl_seconds
        self.root.mkdir(parents=True, exist_ok=True)

    def _entry_dir(self, file_id: str) -> Path:
        return self.root / validate_file_id(file_id)

    def save_file(
        self,
        source_path: Path,
        filename: str,
        media_type: str,
        source_format: str,
        target_format: str,
        ttl_seconds: int,
        extra: dict[str, object] | None = None,
    ) -> ArtifactMeta:
        file_id = uuid4().hex
        # Only publish complete entries. Cleanup ignores the staging directory.
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".saving-") as temp:
            staging = Path(temp)
            safe_name = sanitize_filename(filename)
            dest_path = staging / safe_name
            shutil.copy2(source_path, dest_path)

            now = datetime.now(UTC)
            meta = ArtifactMeta(
                file_id=file_id,
                filename=safe_name,
                media_type=media_type,
                size_bytes=dest_path.stat().st_size,
                source_format=source_format,
                target_format=target_format,
                created_at=now,
                expires_at=now + timedelta(seconds=ttl_seconds),
                extra=dict(extra) if extra else {},
            )
            (staging / "meta.json").write_text(meta.model_dump_json(), encoding="utf-8")
            staging.rename(self.root / file_id)
        return meta

    def get_artifact(self, file_id: str) -> tuple[Path, ArtifactMeta]:
        entry_dir = self._entry_dir(file_id)
        meta = _read_meta(entry_dir)
        if meta is None:
            shutil.rmtree(entry_dir, ignore_errors=True)
            raise ConverterError(status_code=404, code="file_not_found")
        if datetime.now(UTC) >= meta.expires_at:
            shutil.rmtree(entry_dir, ignore_errors=True)
            raise ConverterError(status_code=404, code="file_expired")
        file_path = entry_dir / meta.filename
        if not file_path.is_file() or not file_path.resolve().is_relative_to(entry_dir.resolve()):
            shutil.rmtree(entry_dir, ignore_errors=True)
            raise ConverterError(status_code=404, code="file_not_found")
        return file_path, meta

    def delete_artifact(self, file_id: str) -> bool:
        entry_dir = self._entry_dir(file_id)
        if not entry_dir.exists():
            return False
        shutil.rmtree(entry_dir, ignore_errors=True)
        return True

    def cleanup_expired(self) -> int:
        if not self.root.exists():
            return 0
        now = datetime.now(UTC)
        staging_cutoff = now.timestamp() - max(300, self.ttl_seconds)
        removed = 0
        for entry_dir in list(self.root.iterdir()):
            try:
                if not entry_dir.is_dir():
                    continue
                if entry_dir.name.startswith(".saving-"):
                    if entry_dir.stat().st_mtime < staging_cutoff:
                        shutil.rmtree(entry_dir, ignore_errors=True)
                        removed += 1
                    continue
                if not _FILE_ID_RE.fullmatch(entry_dir.name):
                    continue
                meta = _read_meta(entry_dir)
                if meta is None or now >= meta.expires_at:
                    shutil.rmtree(entry_dir, ignore_errors=True)
                    removed += 1
            except OSError:
                continue
        return removed
