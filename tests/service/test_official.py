# SPDX-License-Identifier: AGPL-3.0-or-later
"""The official catalogs from a fake upstream to the publication, without waiting."""

import asyncio
import json
import os
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import patch
lazy from collections.abc import AsyncGenerator, Awaitable, Callable
lazy from pathlib import Path

import pytest
from tests.support.catalogs import client, general
from tests.support.upstream import Upstream, upstream

from gossnab.net.fetch import open_session
from gossnab.service.clock import Clock
from gossnab.service.lifecycle import Service
from gossnab.service.problems import current_problems
from gossnab.sources.table import Source
from gossnab.storage.lock import DirectoryError, lock_directory
from gossnab.storage.snapshots import load_general, save_general
lazy from gossnab.catalog.holds import GeneralSnapshot


class World:
    """One service whose sources are checked when the test says so."""

    def __init__(self, fake: Upstream, directory: Path) -> None:
        self.fake: Upstream = fake
        self.now: datetime = datetime(2026, 12, 1, tzinfo=UTC)
        self.directory: Path = directory
        self.service: Service = self.restart()

    def restart(self, clock: Clock | None = None) -> Service:
        def source(name: str) -> Source:
            url = self.fake.url
            return Source(
                name=name,
                url=f"{url}/primary/{name}",
                mirror=f"{url}/mirror/{name}",
                interval=300,
                deadline=5,
                max_bytes=1 << 20,
            )

        self.service = Service(
            self.directory,
            general=source("general"),
            client=source("client"),
            clock=clock or Clock(now=lambda: self.now, random=lambda: 0.5),
        )
        return self.service

    async def check(self, minutes: int = 5) -> float:
        self.now += timedelta(minutes=minutes)
        async with open_session() as session:
            wait = await self.service.general.check(session)
            _ = await self.service.client.check(session)
        self.service.builder.build()
        return wait

    def served(self, section: str) -> list[str]:
        document = self.service.builder.publication.general
        assert document is not None
        sections = cast("dict[str, list[dict[str, str]]]", json.loads(document.body))
        return [entry["id"] for entry in sections[section]]


def scenario(test: Callable[[World], Awaitable[None]], directory: Path) -> None:
    @asynccontextmanager
    async def world() -> AsyncGenerator[World]:
        async with upstream() as fake:
            fake.documents = {"/primary/general": general(), "/primary/client": client()}
            yield World(fake, directory)

    async def run() -> None:
        async with world() as here:
            await test(here)

    asyncio.run(run())


def test_example_6_a_duplicate_holds_one_section(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        _ = await world.check()
        broken = general(claude=["x", "x"], gemini=["model-a", "model-b", "new"])
        world.fake.documents["/primary/general"] = broken
        _ = await world.check()
        assert world.served("claude") == ["model-a", "model-b"]
        assert world.served("gemini") == ["model-a", "model-b", "new"]
        assert current_problems(world.service) == ["section_held"]

    scenario(test, tmp_path)


def test_example_7_a_hold_ends_although_the_etag_is_known(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        _ = await world.check()
        _ = await world.check()
        world.fake.documents["/primary/general"] = general(claude=["x", "x"])
        _ = await world.check()
        world.fake.documents["/primary/general"] = general()
        _ = await world.check()
        assert not current_problems(world.service)
        validators = [r.validator for r in world.fake.requests if r.path == "/primary/general"]
        # Only the check after the hold began goes out without a validator (OFF-6).
        assert [validator is not None for validator in validators] == [False, True, True, False]

    scenario(test, tmp_path)


def test_example_13_an_incomplete_first_document_is_not_served_or_stored(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.fake.documents = {"/primary/general": b'{"gemini": []}'}
        _ = await world.check()
        assert world.service.builder.publication.general is None
        assert os.listdir(tmp_path) == []

    scenario(test, tmp_path)


def test_src_3_the_mirror_waits_for_the_third_failure_and_gets_no_etag(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        _ = await world.check()
        newer = general(claude=["newer"])
        world.fake.documents = {"/mirror/general": newer}
        assert [await world.check() for _ in range(2)] == [60, 120]
        assert world.served("claude") == ["model-a", "model-b"]
        assert await world.check() == 300
        assert world.served("claude") == ["newer"]
        world.fake.documents["/primary/general"] = newer
        world.fake.requests.clear()
        _ = await world.check()
        # The snapshot came from the mirror, whose ETag means nothing to the primary.
        assert [r.validator for r in world.fake.requests if "general" in r.path] == [None]

    scenario(test, tmp_path)


def test_cli_1_a_rejected_document_does_not_bring_in_an_older_mirror(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        _ = await world.check()
        served = world.service.builder.publication.client
        broken = {"/primary/client": b'{"models": []}', "/mirror/client": client("older")}
        world.fake.documents |= broken
        for _ in range(4):
            _ = await world.check()
        assert world.service.builder.publication.client == served
        assert world.service.client.error is not None

    scenario(test, tmp_path)


def test_src_3_the_mirror_is_tried_at_once_without_a_snapshot(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.fake.documents = {"/mirror/general": general()}
        _ = await world.check()
        assert world.served("claude") == ["model-a", "model-b"]

    scenario(test, tmp_path)


def test_src_4_the_mirror_is_left_alone_as_long_as_it_asks(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.fake.documents = {}
        world.fake.retry_after = "1800"
        for minutes in (5, 20, 5):
            _ = await world.check(minutes)
        assert [r.path for r in world.fake.requests].count("/mirror/general") == 1
        _ = await world.check(6)
        assert [r.path for r in world.fake.requests].count("/mirror/general") == 2

    scenario(test, tmp_path)


def test_off_4_time_spent_invalid_does_not_count_towards_empty_sections(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        # The mirror stays broken and must not start the primary's 24 hours again.
        world.fake.documents = {"/mirror/general": b"{"}
        for invalid in (general(claude=["x", "x"]), b"["):
            for document in (general(claude=[]), invalid, general(claude=[])):
                world.fake.documents["/primary/general"] = document
                _ = await world.check(12 * 60)
            assert world.service.builder.publication.general is None
        _ = await world.check(24 * 60)
        assert world.served("claude") == []

    scenario(test, tmp_path)


def test_sto_8_the_directory_stays_locked_until_a_write_is_done(tmp_path: Path) -> None:
    writing, finish = threading.Event(), threading.Event()

    def slow(directory: Path, snapshot: GeneralSnapshot) -> None:
        writing.set()
        assert finish.wait(5)
        save_general(directory, snapshot)

    async def test(world: World) -> None:
        with patch("gossnab.service.lifecycle.save_general", slow):
            service = world.restart(Clock())

        async def run() -> None:
            async with service.running():
                _ = await asyncio.to_thread(writing.wait, 5)

        stopping = asyncio.create_task(run())
        _ = await asyncio.to_thread(writing.wait, 5)
        _, pending = await asyncio.wait([stopping], timeout=0.1)
        assert pending
        with pytest.raises(DirectoryError), lock_directory(tmp_path):
            pass
        finish.set()
        await stopping
        with lock_directory(tmp_path):
            assert load_general(tmp_path) is not None

    scenario(test, tmp_path)


def test_sto_6_a_write_that_failed_half_way_is_repaired(tmp_path: Path) -> None:
    failures = iter([False, True, False])

    def save(directory: Path, snapshot: GeneralSnapshot) -> None:
        save_general(directory, snapshot)
        if next(failures):  # as when only the sync of the directory fails
            raise OSError

    async def test(world: World) -> None:
        with patch("gossnab.service.lifecycle.save_general", save):
            _ = world.restart()
        _ = await world.check()
        first = world.service.general.snapshot
        world.fake.documents["/primary/general"] = general(claude=["new"])
        _ = await world.check()
        assert current_problems(world.service) == ["storage_failed"]
        world.fake.documents["/primary/general"] = general()
        _ = await world.check()
        assert not current_problems(world.service)
        assert load_general(tmp_path) == first

    scenario(test, tmp_path)


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anywhere")
def test_sto_6_a_failed_write_is_reported_and_tried_again(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        os.chmod(tmp_path, 0o500)
        _ = await world.check()
        assert world.served("claude")
        assert current_problems(world.service) == ["storage_failed"]
        os.chmod(tmp_path, 0o700)
        _ = await world.check()
        assert not current_problems(world.service)
        assert set(os.listdir(tmp_path)) == {"official-general.json", "official-client.json"}

    scenario(test, tmp_path)


def test_p_5_a_restart_during_an_outage_serves_the_snapshots(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        _ = await world.check()
        before = world.service.builder.publication
        world.fake.documents = {}
        service = world.restart()
        async with service.running():
            after = service.builder.publication
        assert after.general is not None and before.general is not None
        assert after.client is not None and before.client is not None
        assert after.general.body == before.general.body
        assert after.client.body == before.client.body
        world.now += timedelta(hours=6, minutes=1)
        assert current_problems(service) == ["official_stale"]

    scenario(test, tmp_path)


def test_arc_2_changes_are_published_by_the_running_service(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        waits: list[float] = []
        published = asyncio.Event()

        async def sleep(seconds: float) -> None:
            waits.append(seconds)
            if service.builder.publication.client is not None:
                published.set()
            await asyncio.sleep(0 if seconds <= 2 else 60)

        service = world.restart(Clock(sleep=sleep))
        async with asyncio.timeout(5), service.running():
            _ = await published.wait()
        assert world.served("claude") == ["model-a", "model-b"]
        assert 2 in waits

    scenario(test, tmp_path)
