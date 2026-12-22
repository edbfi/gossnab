# SPDX-License-Identifier: AGPL-3.0-or-later
"""The settings and their defaults (11)."""

import datetime
from typing import Annotated, Literal, override
lazy from collections.abc import Mapping
lazy from pathlib import Path

from msgspec import Meta, Struct

RELEASED_AFTER = datetime.date(2026, 10, 1)


class Table(Struct, frozen=True, forbid_unknown_fields=True):
    """A TOML table that rejects unknown keys (CFG-2)."""


class Server(Table, frozen=True, kw_only=True):
    host: str = "127.0.0.1"
    port: Annotated[int, Meta(ge=1, le=65535)] = 8318
    source_url: str = "https://github.com/edbfi/gossnab"


class Storage(Table, frozen=True, kw_only=True):
    directory: Path


class Log(Table, frozen=True, kw_only=True):
    level: Literal["debug", "info", "warning", "error"] = "info"
    format: Literal["text", "json"] = "text"


class Secret:
    """A value that never shows up in logs or tracebacks."""

    def __init__(self, value: str) -> None:
        self._value: str = value

    def reveal(self) -> str:
        return self._value

    @override
    def __repr__(self) -> str:
        return "Secret(…)"


class Cpa(Table, frozen=True, kw_only=True):
    """Exactly one of `key` and `key_file` is set."""

    url: str
    key_file: Path | None = None
    key: Secret | None = None


class Codex(Table, frozen=True, kw_only=True):
    enabled: bool = True
    # The version goes into a URL and headers (CDX-14).
    client_version: Annotated[str, Meta(pattern=r"^(auto|[0-9]+\.[0-9]+\.[0-9]+)\Z")] = "auto"


class AutomaticSection(Table, frozen=True, kw_only=True):
    enabled: bool = True
    released_after: datetime.date = RELEASED_AFTER
    exclude: frozenset[str] = frozenset()


class CodexSection(Table, frozen=True, kw_only=True):
    exclude: frozenset[str] = frozenset()


class Sections(Table, frozen=True, kw_only=True):
    """Both hold every section of their kind, configured or not."""

    automatic: Mapping[str, AutomaticSection]
    codex: Mapping[str, CodexSection]


class Settings(Table, frozen=True, kw_only=True):
    server: Server = Server()
    storage: Storage
    log: Log = Log()
    cpa: Cpa | None = None
    codex: Codex = Codex()
    sections: Sections
