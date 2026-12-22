"""Lightweight JSON-backed localization loader (default locale: en)."""

from __future__ import annotations

import json
from pathlib import Path

_DEFAULT_LOCALES_DIR = Path(__file__).parent / "locales"
_FALLBACK_LOCALE = "en"


def _parse_accept_language(header: str) -> list[str]:
    """Parse Accept-Language entries sorted by descending q-value, dropping q <= 0."""
    weighted: list[tuple[float, int, str]] = []
    for index, raw_part in enumerate(header.split(",")):
        part = raw_part.strip()
        if not part:
            continue
        pieces = part.split(";")
        lang_tag = pieces[0].strip()
        if not lang_tag:
            continue
        quality = 1.0
        for param in pieces[1:]:
            key, _, val = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    quality = float(val.strip())
                except ValueError:
                    quality = 0.0
                break
        if quality > 0.0:
            weighted.append((quality, index, lang_tag))
    weighted.sort(key=lambda item: (-item[0], item[1]))
    return [tag for _, _, tag in weighted]


class Translator:
    """Loads every *.json file in locales_dir so new languages need no Python changes."""

    def __init__(self, locales_dir: Path | None = None) -> None:
        self._dir = locales_dir or _DEFAULT_LOCALES_DIR
        self._catalogs: dict[str, dict[str, dict[str, str]]] = {}
        for path in sorted(self._dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._catalogs[path.stem.lower()] = data
        self.available_locales: tuple[str, ...] = tuple(sorted(self._catalogs))

    def _normalize(self, raw: str | None) -> str | None:
        if not raw:
            return None
        tag = raw.strip().lower().split(";", 1)[0].split("-", 1)[0].split("_", 1)[0]
        if tag in self._catalogs:
            return tag
        return None

    def resolve_locale(
        self,
        query_lang: str | None,
        accept_language: str | None,
        default_locale: str = _FALLBACK_LOCALE,
    ) -> str:
        """Pick the best supported locale: query param -> Accept-Language -> default -> en."""
        direct = self._normalize(query_lang)
        if direct is not None:
            return direct

        if accept_language:
            for tag in _parse_accept_language(accept_language):
                matched = self._normalize(tag)
                if matched is not None:
                    return matched

        configured = self._normalize(default_locale)
        if configured is not None:
            return configured
        return _FALLBACK_LOCALE

    def translate(self, key: str, locale: str, **params: object) -> str:
        """Resolve a dotted key like 'errors.empty_file' with English fallback."""
        section, _, item = key.partition(".")
        if not item:
            return key
        template = self._catalogs.get(locale, {}).get(section, {}).get(item)
        if template is None:
            template = self._catalogs.get(_FALLBACK_LOCALE, {}).get(section, {}).get(item)
        if template is None:
            return key
        return template.format(**params) if params else template

    def ui_strings(self, locale: str) -> dict[str, str]:
        """Return UI strings for locale merged over the English fallback catalog."""
        merged = dict(self._catalogs.get(_FALLBACK_LOCALE, {}).get("ui", {}))
        merged.update(self._catalogs.get(locale, {}).get("ui", {}))
        return merged

    def locale_labels(self) -> dict[str, str]:
        """Return native display labels for every loaded locale."""
        return {
            code: catalog.get("ui", {}).get("locale_name", code.upper())
            for code, catalog in self._catalogs.items()
        }
