# SPDX-License-Identifier: AGPL-3.0-or-later
"""One service, a fake upstream and a clock that a scenario moves."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import cast
lazy from collections.abc import AsyncGenerator, Awaitable, Callable
lazy from pathlib import Path

from tests.support.catalogs import client, general, metadata, ultra_page
from tests.support.cpa import FakeCpa, fake_cpa
from tests.support.upstream import Upstream, upstream

from gossnab.config.load import load_settings
from gossnab.net.fetch import open_session
from gossnab.service.clock import Clock
from gossnab.service.lifecycle import Service
from gossnab.service.sources import Sources, Table
from gossnab.sources.table import Source


async def _shortened(seconds: float) -> None:
    """Skip the 2 seconds a build waits for more changes, but no longer waits."""
    await asyncio.sleep(0 if seconds <= 2 else seconds)


START = datetime(2026, 12, 1, tzinfo=UTC)


class World:
    """One service whose sources are checked when the test says so."""

    def __init__(self, fake: Upstream, directory: Path) -> None:
        self.fake: Upstream = fake
        self.now: datetime = START
        # Seconds by which a scenario has set back the time of day.
        self.set_back: float = 0
        self.directory: Path = directory
        # Text of the configuration file.
        self.configuration: str = ""
        self.service: Service = self.restart()

    def restart(self, clock: Clock | None = None) -> Service:
        file = self.directory.with_name("gossnab.toml")
        _ = file.write_text(self.configuration)
        environ = {"GOSSNAB_CONFIG": str(file), "GOSSNAB_DATA_DIR": str(self.directory)}
        self.service = Service(
            load_settings(environ),
            table=self.table,
            clock=clock
            or Clock(
                now=lambda: self.now,
                monotonic=lambda: self.monotonic,
                sleep=_shortened,
                random=lambda: 0.5,
            ),
        )
        return self.service

    @property
    def table(self) -> Table:
        return Table(
            general=self._source("general"),
            client=self._source("client"),
            metadata=self._source("metadata", mirror=False),
            ultra=self._source("ultra", mirror=False),
            codex_version=self._source("codex-version", mirror=False),
        )

    @property
    def sources(self) -> Sources:
        return self.service.sources

    def _source(self, name: str, *, mirror: bool = True) -> Source:
        return Source(
            name=name,
            url=f"{self.fake.url}/primary/{name}",
            mirror=f"{self.fake.url}/mirror/{name}" if mirror else None,
            interval=300,
            deadline=5,
            max_bytes=1 << 20,
        )

    async def check(self, minutes: int = 5) -> float:
        """Check every source once after these minutes; return the general catalog's next wait."""
        self.now += timedelta(minutes=minutes)
        async with open_session() as session:
            wait = await self.sources.general.check(session)
            _ = await self.sources.client.check(session)
            _ = await self.sources.metadata.check(session)
            _ = await self.sources.check_ultra(session)
            _ = await self.sources.codex_version.check(session)
        self.service.builder.build()
        return wait

    @property
    def monotonic(self) -> float:
        return (self.now - START).total_seconds() + self.set_back

    async def notify(self, minutes: float = 0) -> float:
        """Let the notifier act once after these minutes; return its next wait in seconds."""
        self.now += timedelta(minutes=minutes)
        assert self.service.notifier is not None
        async with asyncio.timeout(5), open_session() as session:
            return await self.service.notifier.step(session)

    async def ask(self, minutes: float = 0, *, limit: float = 5) -> float:
        """Let the Codex module make one pass after these minutes, and build; return its wait."""
        self.now += timedelta(minutes=minutes)
        assert self.service.codex is not None
        async with asyncio.timeout(limit), open_session() as session:
            wait = await self.service.codex.step(session)
        self.service.builder.build()
        return wait

    def templates(self) -> list[str]:
        """Return the slugs in the client catalog."""
        document = self.service.builder.publication.client
        assert document is not None
        catalog = cast("dict[str, list[dict[str, str]]]", json.loads(document.body))
        return [template["slug"] for template in catalog["models"]]

    def served(self, section: str) -> list[str]:
        document = self.service.builder.publication.general
        assert document is not None
        sections = cast("dict[str, list[dict[str, str]]]", json.loads(document.body))
        return [entry["id"] for entry in sections[section]]


def scenario(test: Callable[[World], Awaitable[None]], directory: Path) -> None:
    @asynccontextmanager
    async def world() -> AsyncGenerator[World]:
        async with upstream() as fake:
            fake.documents = {
                "/primary/general": general(),
                "/primary/client": client(),
                "/primary/metadata": metadata(),
                "/primary/ultra": ultra_page(),
                "/primary/codex-version": b'{"version": "1.2.3"}',
            }
            yield World(fake, directory)

    async def run() -> None:
        async with world() as here:
            await test(here)

    asyncio.run(run())


def stored(directory: Path) -> list[str]:
    """Return the content of every file, the logs included."""
    return [path.read_text() for path in directory.rglob("*") if path.is_file()]


def key_path(directory: Path) -> Path:
    return directory.with_name(f"{directory.name}.key")


def with_cpa(
    directory: Path, test: Callable[[World, FakeCpa], Awaitable[None]], key: str | None = "right"
) -> None:
    """Run a scenario with [cpa] configured and this key in its file."""
    key_file = key_path(directory)
    if key is not None:
        _ = key_file.write_text(key)

    async def run(world: World) -> None:
        async with fake_cpa() as cpa:
            world.configuration = f'[cpa]\nurl = "{cpa.url}"\nkey_file = "{key_file}"\n'
            _ = world.restart()
            await test(world, cpa)

    scenario(run, directory)
