# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sends one request within fixed bounds (SRC-1 to SRC-3, SRC-6, SRC-8)."""

import asyncio
import re
import zlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from importlib.metadata import version
lazy from collections.abc import AsyncGenerator, Callable

import aiohttp
from msgspec import Struct

from gossnab.net.retry import parse_retry_after
lazy from gossnab.config.settings import Secret

type Session = aiohttp.ClientSession

ETAG = re.compile(r'(W/)?"[!#-~]*"')
DAMAGED = "damaged or incomplete answer"


class Download(Struct, frozen=True, kw_only=True):
    body: bytes
    etag: str | None


class Answer(Struct, frozen=True, kw_only=True):
    status: int
    body: bytes


class FetchError(Exception):
    """A request failed. The message is safe to show in /status."""

    def __init__(self, reason: str, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after: float | None = retry_after


def open_session() -> Session:
    """Create the session that all requests share. Use it with `async with`."""
    return aiohttp.ClientSession(
        headers={"User-Agent": f"gossnab/{version('gossnab')}", "Accept-Encoding": "gzip"},
        cookie_jar=aiohttp.DummyCookieJar(),
        # aiohttp reports a gzip body that ends too early as complete, so _read decompresses.
        auto_decompress=False,
        # Each request sets its own deadline.
        timeout=aiohttp.ClientTimeout(total=None),
    )


async def fetch(
    session: Session, url: str, *, deadline: float, max_bytes: int, etag: str | None = None
) -> Download | None:
    """Return the document, or None if it still matches `etag`; raise FetchError otherwise.

    `deadline` is in seconds and covers everything; `max_bytes` counts decompressed bytes.
    """
    headers = {} if etag is None else {"If-None-Match": etag}
    async with _request(session, "GET", url, headers=headers, deadline=deadline) as response:
        if response.status == 304 and etag is not None:
            return None
        _check_status(response)
        body = await _read(response, max_bytes)
        return Download(body=body, etag=_etag(response))


async def call(
    session: Session,
    method: str,
    url: str,
    *,
    token: Secret,
    json: bytes | None,
    deadline: float,
    max_bytes: int,
    check: Callable[[int], None],
) -> Answer:
    """Send an authorised request and return the answer, whatever its status; raise FetchError.

    `check` sees the status before the body is read, so what it raises does not depend on the body.
    """
    headers = {"Authorization": f"Bearer {token.reveal()}"}
    if json is not None:
        headers["Content-Type"] = "application/json"
    async with _request(
        session, method, url, headers=headers, deadline=deadline, body=json
    ) as response:
        check(response.status)
        if 300 <= response.status < 400:
            raise FetchError(f"unexpected HTTP status {response.status}")
        return Answer(status=response.status, body=await _read(response, max_bytes))


@asynccontextmanager
async def _request(
    session: Session,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    deadline: float,
    body: bytes | None = None,
) -> AsyncGenerator[aiohttp.ClientResponse]:
    """Keep the deadline until the caller has read the answer, and explain what went wrong."""
    try:
        async with (
            asyncio.timeout(deadline),
            session.request(
                method, url, headers=headers, data=body, allow_redirects=False
            ) as response,
        ):
            yield response
    except TimeoutError:
        raise FetchError(f"no complete answer within {deadline:g} seconds") from None
    except aiohttp.ClientError as error:
        # aiohttp's own messages can quote the URL and the answer.
        raise FetchError(_reason(error)) from None


def _check_status(response: aiohttp.ClientResponse) -> None:
    if response.status == 200:
        return
    header = response.headers.get("Retry-After")
    raise FetchError(
        f"unexpected HTTP status {response.status}",
        None if header is None else parse_retry_after(header, datetime.now(UTC)),
    )


async def _read(response: aiohttp.ClientResponse, max_bytes: int) -> bytes:
    encoding = ", ".join(response.headers.getall("Content-Encoding", [])).lower()
    if encoding not in {"", "identity", "gzip"}:
        raise FetchError("unsupported content encoding")
    gzip = zlib.decompressobj(wbits=31) if encoding == "gzip" else None
    body = bytearray()
    async for chunk in response.content.iter_any():
        try:
            # One byte over the cap is enough to know that the document is too large.
            body += gzip.decompress(chunk, max_bytes + 1 - len(body)) if gzip else chunk
        except zlib.error:
            raise FetchError(DAMAGED) from None
        if len(body) > max_bytes:
            raise FetchError(f"larger than {max_bytes} bytes")
        if gzip and gzip.unused_data:
            raise FetchError(DAMAGED)
    if gzip and not gzip.eof:
        raise FetchError(DAMAGED)
    return body.take_bytes()


def _etag(response: aiohttp.ClientResponse) -> str | None:
    """Return the ETag if it is well-formed, as it is stored and sent back."""
    etag = response.headers.get("ETag", "")
    return etag if ETAG.fullmatch(etag) else None


def _reason(error: aiohttp.ClientError) -> str:
    match error:
        case aiohttp.ClientConnectorDNSError():
            return "host name not found"
        case aiohttp.ClientSSLError() | aiohttp.ClientConnectorCertificateError():
            return "TLS connection failed"
        case aiohttp.ClientConnectorError():
            return "connection failed"
        case aiohttp.ClientPayloadError():
            return DAMAGED
        case aiohttp.ClientResponseError():
            return "invalid HTTP answer"
        case _:
            return "connection lost"
