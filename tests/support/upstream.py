# SPDX-License-Identifier: AGPL-3.0-or-later
"""A fake upstream that serves whatever a test puts into it."""

from contextlib import asynccontextmanager
from typing import cast
lazy from collections.abc import AsyncGenerator

from aiohttp import web
from msgspec import Struct


class Request(Struct, frozen=True, kw_only=True):
    path: str
    validator: str | None


class Upstream:
    """Documents by path. A path without a document answers 500."""

    def __init__(self) -> None:
        self.url: str = ""
        self.documents: dict[str, bytes] = {}
        self.requests: list[Request] = []
        self.retry_after: str | None = None

    async def answer(self, request: web.Request) -> web.Response:
        validator = request.headers.get("If-None-Match")
        self.requests.append(Request(path=request.path, validator=validator))
        body = self.documents.get(request.path)
        if body is None:
            headers = {} if self.retry_after is None else {"Retry-After": self.retry_after}
            return web.Response(status=500, headers=headers)
        # Like GitHub, the same content always has the same ETag.
        etag = f'"{hash(body)}"'
        if validator == etag:
            return web.Response(status=304)
        return web.Response(body=body, headers={"ETag": etag})


@asynccontextmanager
async def upstream() -> AsyncGenerator[Upstream]:
    fake = Upstream()
    app = web.Application()
    _ = app.router.add_get("/{path:.*}", fake.answer)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        _, port = cast("tuple[str, int]", runner.addresses[0])
        fake.url = f"http://127.0.0.1:{port}"
        yield fake
    finally:
        await runner.cleanup()
