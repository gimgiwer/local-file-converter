"""Structured domain exceptions resolved to localized HTTP responses."""

from __future__ import annotations


class ConverterError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        params: dict[str, object] | None = None,
        extra: dict[str, object] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.params: dict[str, object] = dict(params) if params else {}
        self.extra: dict[str, object] = dict(extra) if extra else {}
