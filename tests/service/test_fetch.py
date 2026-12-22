# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import gzip
import itertools
import tracemalloc
from contextlib import asynccontextmanager, closing, suppress
from email.parser import BytesHeaderParser
from importlib.metadata import version
from typing import cast
lazy from collections.abc import AsyncGenerator, Callable, Iterable
lazy from email.message import Message

import pytest

from gossnab.config.settings import Secret
from gossnab.net.fetch import Answer, Download, FetchError, call, fetch, open_session

MIB = 1 << 20
GZIP = "Content-Encoding: gzip"


def answer(body: bytes = b"", *headers: str, status: str = "200 OK") -> bytes:
    lines = [f"HTTP/1.1 {status}", f"Content-Length: {len(body)}", *headers, "", ""]
    return "\r\n".join(lines).encode("latin-1") + body


@asynccontextmanager
async def upstream(*answers: Iterable[bytes]) -> AsyncGenerator[tuple[str, list[Message]]]:
    """Give each request the next answer, piece by piece; yield the address and the requests."""
    requests: list[Message] = []
    remaining = iter(answers)

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with closing(writer), suppress(ConnectionError, asyncio.IncompleteReadError):
            while True:
                _, _, headers = (await reader.readuntil(b"\r\n\r\n")).partition(b"\r\n")
                requests.append(BytesHeaderParser().parsebytes(headers))
                for piece in next(remaining):
                    writer.write(piece)
                    await writer.drain()
                    await asyncio.sleep(0.01)
                    if b"Connection: close" in piece:
                        return

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    _, port = cast("tuple[str, int]", server.sockets[0].getsockname())
    try:
        yield f"127.0.0.1:{port}", requests
    finally:
        server.close()
        server.close_clients()


def get(
    pieces: Iterable[bytes],
    *,
    etag: str | None = None,
    max_bytes: int = MIB,
    deadline: float = 5,
    scheme: str = "http",
) -> tuple[Download | None, list[Message]]:
    async def run() -> tuple[Download | None, list[Message]]:
        async with (
            asyncio.timeout(8),  # fails the test if fetch ignores its own deadline
            upstream(pieces) as (address, requests),
            open_session() as session,
        ):
            url = f"{scheme}://{address}/"
            result = await fetch(session, url, deadline=deadline, max_bytes=max_bytes, etag=etag)
            return result, requests

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("scheme", "pieces"),
    [
        ("https", []),  # connecting: the TLS handshake gets no answer
        ("http", []),
        ("http", itertools.chain([b"HTTP/1.1 200 OK\r\n\r\n"], itertools.repeat(b"x"))),
    ],
    ids=["connecting", "headers", "body"],
)
def test_src_1_deadline_covers_everything(scheme: str, pieces: Iterable[bytes]) -> None:
    with pytest.raises(FetchError, match=r"within 0\.2 seconds"):
        _ = get(pieces, scheme=scheme, deadline=0.2)


@pytest.mark.parametrize("compressed", [False, True])
def test_src_1_cap_counts_decompressed_bytes(compressed: bool) -> None:
    body = bytes(5000)
    raw = answer(gzip.compress(body), GZIP) if compressed else answer(body)
    result, _ = get([raw], max_bytes=5000)
    assert result == Download(body=body, etag=None)
    with pytest.raises(FetchError, match="larger than 4999 bytes"):
        _ = get([raw], max_bytes=4999)


def test_src_1_a_decompression_bomb_is_stopped_early() -> None:
    raw = answer(gzip.compress(bytes(64 * MIB), compresslevel=1), GZIP)
    tracemalloc.start()
    try:
        with pytest.raises(FetchError, match="larger than"):
            _ = get([raw])
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 8 * MIB


@pytest.mark.parametrize("headers", [["Content-Encoding: gzip, gzip"], [GZIP, GZIP]])
def test_src_1_stacked_encodings_are_not_passed_on_undecoded(headers: list[str]) -> None:
    with pytest.raises(FetchError, match="unsupported content encoding"):
        _ = get([answer(gzip.compress(gzip.compress(b"{}")), *headers)])


@pytest.mark.parametrize(
    "raw",
    [
        answer(gzip.compress(b"{}")[:-9], GZIP),
        answer(gzip.compress(b"{}") + b"more", GZIP),
        answer(b"", GZIP),
        answer(b"{}", "Connection: close").replace(b"Length: 2", b"Length: 3"),
    ],
    ids=["cut", "trailing", "empty", "short"],
)
def test_src_5_an_incomplete_document_is_an_error(raw: bytes) -> None:
    with pytest.raises(FetchError, match="damaged or incomplete"):
        _ = get([raw])


def test_src_2_redirects_are_not_followed() -> None:
    async def run() -> int:
        redirect = answer(b"", "Location: /elsewhere", status="302 Found")
        async with (
            upstream([redirect], [answer(b"{}")]) as (address, requests),
            open_session() as session,
        ):
            with pytest.raises(FetchError, match="302"):
                _ = await fetch(session, f"http://{address}/", deadline=5, max_bytes=MIB)
            return len(requests)

    assert asyncio.run(run()) == 1


def test_src_3_the_validator_is_sent_and_304_means_not_modified() -> None:
    result, [request] = get([answer(status="304 Not Modified")], etag='W/"a"')
    assert result is None
    assert request["If-None-Match"] == 'W/"a"'


def test_src_3_304_without_a_validator_is_an_error() -> None:
    with pytest.raises(FetchError, match="304"):
        _ = get([answer(status="304 Not Modified")])


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ('ETag: "a"', '"a"'),
        ('ETag: W/"a"', 'W/"a"'),
        ("ETag: a", None),
        ('ETag: "\xe9"', None),  # could be neither stored nor sent back
    ],
)
def test_src_3_returns_a_usable_etag(header: str, expected: str | None) -> None:
    result, _ = get([answer(b"{}", header)])
    assert result == Download(body=b"{}", etag=expected)


def test_src_4_failures_carry_retry_after() -> None:
    with pytest.raises(FetchError) as error:
        _ = get([answer(b"", "Retry-After: 120", status="429 Too Many Requests")])
    assert error.value.retry_after == 120


def test_src_6_requests_identify_only_the_software(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")  # would fail if it were used
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)

    async def run() -> list[Message]:
        first, second = [answer(b"{}", "Set-Cookie: a=b")], [answer(b"{}")]
        async with (
            upstream(first, second) as (address, requests),
            open_session() as session,
        ):
            # Cookies are never kept for bare IP addresses, so use a name.
            url = f"http://{address.replace('127.0.0.1', 'localhost')}/"
            for _ in range(2):
                _ = await fetch(session, url, deadline=5, max_bytes=MIB)
            return requests

    requests = asyncio.run(run())
    assert len(requests) == 2
    for request in requests:
        assert set(request) == {"Host", "User-Agent", "Accept", "Accept-Encoding"}
        assert request["User-Agent"] == f"gossnab/{version('gossnab')}"


@pytest.mark.parametrize(
    "raw",
    [
        answer(b"hunter2", status="500 hunter2"),
        answer(b"hunter2", GZIP),
        b"hunter2\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nhunter2\r\n",
        answer(b"", f"X: {'hunter2' * 2000}"),
    ],
    ids=["status", "encoding", "protocol", "chunks", "header"],
)
def test_12_1_failures_do_not_quote_the_answer(raw: bytes) -> None:
    with pytest.raises(FetchError, match=r".") as error:
        _ = get([raw])
    assert "hunter2" not in str(error.value)


def test_12_1_connection_failures_do_not_quote_the_url() -> None:
    async def run() -> None:
        async with open_session() as session:
            url = "http://user:hunter2@127.0.0.1:1/"
            _ = await fetch(session, url, deadline=5, max_bytes=MIB)

    with pytest.raises(FetchError, match=r"^connection failed$"):
        asyncio.run(run())


def post(
    *answers: bytes, body: bytes | None = b"{}", check: Callable[[int], None] = lambda _: None
) -> tuple[Answer | str, list[Message]]:
    """Send one authorised request; return the answer or the error, and what was received."""

    async def run() -> tuple[Answer | str, list[Message]]:
        async with (
            asyncio.timeout(8),
            upstream(*([answer] for answer in answers)) as (address, requests),
            open_session() as session,
        ):
            try:
                result = await call(
                    session,
                    "POST",
                    f"http://{address}/",
                    token=Secret("hunter2"),
                    json=body,
                    deadline=5,
                    max_bytes=100,
                    check=check,
                )
            except FetchError as error:
                return str(error), requests
            return result, requests

    return asyncio.run(run())


@pytest.mark.parametrize("body", [None, b"{}"])
def test_appendix_a_requests_are_authorised(body: bytes | None) -> None:
    result, [request] = post(answer(b"[]", status="502 Bad Gateway"), body=body)
    assert result == Answer(status=502, body=b"[]")
    assert request["Authorization"] == "Bearer hunter2"
    assert int(request["Content-Length"]) == len(body or b"")


@pytest.mark.parametrize("status", ["302 Found", "307 Temporary Redirect"])
def test_12_1_a_redirect_does_not_carry_the_key_elsewhere(status: str) -> None:
    redirect = answer(b"", "Location: /elsewhere", status=status)
    result, requests = post(redirect, answer(b"{}"))
    assert result == f"unexpected HTTP status {status[:3]}"
    assert len(requests) == 1


def test_src_8_answers_are_capped() -> None:
    result, _ = post(answer(bytes(101)))
    assert result == "larger than 100 bytes"


def test_key_1_the_status_counts_even_if_the_body_is_damaged() -> None:
    seen: list[int] = []
    result, _ = post(answer(b"x", GZIP, status="401 Unauthorized"), check=seen.append)
    assert seen == [401]
    assert result == "damaged or incomplete answer"
