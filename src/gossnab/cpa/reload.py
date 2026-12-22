# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asks CPA to read its catalogs again, and judges the answer (NTF-3, NTF-5)."""

from typing import Literal
from urllib.parse import urlsplit, urlunsplit
lazy from collections.abc import Mapping

import msgspec
from msgspec import Struct

from gossnab.net.fetch import FetchError
from gossnab.sources.table import CLIENT, GENERAL, MIB
lazy from gossnab.cpa.client import Calls
lazy from gossnab.net.fetch import Answer

DEADLINE = 120.0
MAX_BYTES = MIB
UNKNOWN_SOURCE = "a file or an invalid URL"
OFFICIAL_URLS = {GENERAL.url, GENERAL.mirror, CLIENT.url, CLIENT.mirror}


class Reload(Struct, frozen=True, kw_only=True):
    """The result of one request. Everything in it is safe to show in /status."""

    problem: Literal["cpa_unreachable", "cpa_not_configured"] | None = None
    error: str | None = None
    # Where CPA reads each catalog from.
    sources: Mapping[str, str] = {}


class _Catalog(Struct, frozen=True, kw_only=True):
    source: str = ""
    refreshed: bool = False
    skipped: bool = False


class _Catalogs(Struct, frozen=True, kw_only=True):
    """Leaves out catalogs that Gossnab does not serve."""

    general: _Catalog = msgspec.field(name="catalog", default=_Catalog())
    client: _Catalog = msgspec.field(name="codex-catalog", default=_Catalog())


class _Result(Struct, frozen=True, kw_only=True):
    catalogs: _Catalogs


async def reload(calls: Calls, *, client_catalog: bool) -> Reload:
    """Send one request. `client_catalog` tells whether that catalog matters too (NTF-3)."""
    try:
        answer = await calls.send("POST", "models/refresh", deadline=DEADLINE, max_bytes=MAX_BYTES)
    except FetchError as error:
        return Reload(problem="cpa_unreachable", error=str(error))
    return judge(answer, client_catalog=client_catalog)


def judge(answer: Answer, *, client_catalog: bool) -> Reload:
    """Look at the body only: CPA sends 502 if any catalog fails, also one we do not serve."""
    try:
        catalogs = msgspec.json.decode(answer.body, type=_Result).catalogs
    except ValueError, RecursionError:
        return Reload(
            problem="cpa_unreachable", error=f"unexpected answer with HTTP status {answer.status}"
        )
    checked = {"catalog": catalogs.general}
    if client_catalog:
        checked["codex-catalog"] = catalogs.client
    sources = {name: _shown(catalog.source) for name, catalog in checked.items()}
    foreign = [
        name
        for name, catalog in checked.items()
        if catalog.skipped or _without_secrets(catalog.source) in OFFICIAL_URLS
    ]
    # First, because this one is worth another try (NTF-4), whatever the other catalog does.
    if failed := [
        n for n, catalog in checked.items() if not catalog.refreshed and n not in foreign
    ]:
        return Reload(
            problem="cpa_unreachable",
            error=f"CPA could not reload: {', '.join(failed)}",
            sources=sources,
        )
    if foreign:
        return Reload(
            problem="cpa_not_configured",
            error=f"CPA does not read from Gossnab: {', '.join(foreign)}",
            sources=sources,
        )
    return Reload(sources=sources)


def _shown(source: str) -> str:
    """Return where a source is. Even its path may hold a secret (NTF-5)."""
    if source in {"", "embed", "disabled"}:
        return source
    try:
        parts = urlsplit(source)
        host, port = parts.hostname, parts.port
    except ValueError:
        return UNKNOWN_SOURCE
    if not host or parts.scheme not in {"http", "https"}:
        return UNKNOWN_SOURCE
    name = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{name}" + ("" if port is None else f":{port}")


def _without_secrets(source: str) -> str:
    """Return the URL without user info, query and fragment, or nothing if it is no web address."""
    try:
        parts = urlsplit(source)
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"}:
        return ""
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))
