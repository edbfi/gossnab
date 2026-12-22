# SPDX-License-Identifier: AGPL-3.0-or-later
"""A fake CPA whose management API logs in, locks out and reloads like the real one."""

import asyncio
from contextlib import asynccontextmanager
from typing import cast
lazy from collections.abc import AsyncGenerator

from aiohttp import web

FAILURES_BEFORE_BLOCK = 5


def catalogs(**changes: dict[str, object]) -> dict[str, object]:
    """Return a reload's answer in which CPA has read both catalogs from Gossnab."""
    names = {"catalog": "models.json", "codex_catalog": "codex_client_models.json"}
    return {
        "ok": True,
        "catalogs": {
            name.replace("_", "-"): {"source": f"http://gossnab:8318/{file}", "refreshed": True}
            | changes.get(name, {})
            for name, file in names.items()
        },
    }


class FakeCpa:
    def __init__(self) -> None:
        self.url: str = ""
        self.key: str = "right"
        # Method and path of every request, whatever came of it.
        self.requests: list[str] = []
        self.failed_logins: int = 0
        self.most_at_once: int = 0
        # Answers a request that has logged in.
        self.status: int = 200
        self.answer: dict[str, object] = catalogs()
        # While cleared, requests wait after they have arrived.
        self.open: asyncio.Event = asyncio.Event()
        self.open.set()
        self._running: int = 0
        self._arrival: asyncio.Event = asyncio.Event()

    async def arrived(self, count: int) -> None:
        """Wait until this many requests have arrived."""
        while len(self.requests) < count:
            self._arrival.clear()
            _ = await self._arrival.wait()

    async def handle(self, request: web.Request) -> web.Response:
        self.requests.append(f"{request.method} {request.path}")
        self._arrival.set()
        self._running += 1
        self.most_at_once = max(self.most_at_once, self._running)
        try:
            _ = await self.open.wait()
        finally:
            self._running -= 1
        if self.failed_logins >= FAILURES_BEFORE_BLOCK:
            return web.json_response({"error": "IP banned"}, status=403)
        if request.headers.get("Authorization") != f"Bearer {self.key}":
            self.failed_logins += 1
            return web.json_response({"error": "invalid management key"}, status=401)
        self.failed_logins = 0
        return web.json_response(self.answer, status=self.status)


@asynccontextmanager
async def fake_cpa() -> AsyncGenerator[FakeCpa]:
    fake = FakeCpa()
    app = web.Application()
    _ = app.router.add_route("*", "/{path:.*}", fake.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        _, port = cast("tuple[str, int]", runner.addresses[0])
        fake.url = f"http://127.0.0.1:{port}"
        yield fake
    finally:
        fake.open.set()
        await runner.cleanup()
