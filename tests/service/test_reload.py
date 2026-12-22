# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reloads of a fake CPA after changes of the publication."""

import asyncio
import json
from datetime import timedelta
from unittest.mock import patch
lazy from collections.abc import Awaitable, Callable
lazy from pathlib import Path

import pytest
from litestar.testing import AsyncTestClient
from tests.support.catalogs import general, metadata, model
from tests.support.cpa import FakeCpa, catalogs, fake_cpa
from tests.support.world import World, scenario

from gossnab.cpa.key import CallsStoppedError
from gossnab.net.fetch import open_session
from gossnab.service.clock import Clock
from gossnab.service.problems import current_problems
from gossnab.web.app import create_app

RELOAD = "POST /v8/management/models/refresh"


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


async def change(world: World, name: str, minutes: int = 5) -> None:
    world.fake.documents["/primary/general"] = general(claude=[name])
    _ = await world.check(minutes)


async def assert_idle(world: World) -> None:
    """Check that the notifier waits for a publication."""
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            _ = await world.notify(120)


async def start(world: World) -> None:
    """Publish the first polls and get the startup reload out of the way."""
    _ = await world.check()
    assert await world.notify() == 0


def test_example_2_one_change_causes_one_reload(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        world.fake.documents["/primary/metadata"] = metadata(anthropic=[model("claude-example-6")])
        _ = await world.check()
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD]
        await change(world, "claude-example-6")
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD] * 2
        _ = await world.check()  # nothing new
        await assert_idle(world)
        assert cpa.requests == [RELOAD] * 2
        assert not current_problems(world.service)

    with_cpa(tmp_path, test)


def test_example_11_a_wrong_key_causes_one_request_until_it_changes(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        management = world.service.management
        assert management is not None

        async def other_user() -> None:
            """Make a call as the Codex module would."""
            async with open_session() as session, management.group(session) as calls:
                _ = await calls.send("GET", "credentials", deadline=5, max_bytes=1000)

        _ = await world.check()
        cpa.open.clear()
        async with asyncio.TaskGroup() as tasks:
            reload = tasks.create_task(world.notify())
            await cpa.arrived(1)
            other = tasks.create_task(asyncio.wait([asyncio.create_task(other_user())]))
            await asyncio.sleep(0)
            cpa.open.set()
        assert reload.result() == 0
        [stopped], _ = other.result()
        assert isinstance(stopped.exception(), CallsStoppedError)
        for name in ("a", "b", "c"):
            await change(world, name)
            for _ in range(20):
                _ = await world.notify(1)
            with pytest.raises(CallsStoppedError):
                await other_user()
        assert cpa.requests == [RELOAD]
        assert current_problems(world.service) == ["cpa_auth_rejected"]
        _ = key_path(tmp_path).write_text("right\n")
        assert await world.notify(1) == 0
        assert cpa.requests == [RELOAD] * 2
        assert not current_problems(world.service)

    with_cpa(tmp_path, test, key="wrong")


def test_key_4_the_file_is_looked_at_every_minute_without_a_request(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        _ = await world.check()
        assert await world.notify() == 0
        assert await world.notify() == 60
        assert current_problems(world.service) == ["cpa_key_unusable"]
        assert not cpa.requests
        _ = key_path(tmp_path).write_text("right")
        assert await world.notify(1) == 0
        assert cpa.requests == [RELOAD]

    with_cpa(tmp_path, test, key=None)


@pytest.mark.parametrize(("status", "minutes"), [(403, 35), (404, 60)])
def test_key_2_and_3_a_refusal_is_not_repeated_early(
    tmp_path: Path, status: int, minutes: int
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.status = status
        await start(world)
        cpa.status = 200
        for minute in range(minutes - 1):
            await change(world, f"new-{minute}", minutes=1)
            _ = await world.notify()
        assert cpa.requests == [RELOAD]
        assert current_problems(world.service) == ["cpa_unreachable"]
        _ = await world.notify(1)
        assert cpa.requests == [RELOAD] * 2

    with_cpa(tmp_path, test)


def test_ntf_1_at_most_one_reload_a_minute(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        await start(world)
        for name in ("a", "b"):
            await change(world, name, minutes=0)
            assert await world.notify() == 60
        assert cpa.requests == [RELOAD]
        assert await world.notify(1) == 0
        await assert_idle(world)
        assert cpa.requests == [RELOAD] * 2

    with_cpa(tmp_path, test)


@pytest.mark.parametrize("answer", [catalogs(), catalogs(catalog={"skipped": True}), {}])
def test_ntf_4_a_publication_during_a_reload_causes_another(
    tmp_path: Path, answer: dict[str, object]
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.answer = answer
        _ = await world.check()
        cpa.open.clear()
        async with asyncio.TaskGroup() as tasks:
            _ = tasks.create_task(world.notify())
            await cpa.arrived(1)
            await change(world, "new", minutes=0)
            cpa.open.set()
        assert await world.notify() == 60
        assert await world.notify(1) == 0
        assert cpa.requests == [RELOAD] * 2

    with_cpa(tmp_path, test)


def test_ntf_4_a_publication_does_not_inherit_the_failure_of_an_older_reload(
    tmp_path: Path,
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.answer = {}
        _ = await world.check()
        cpa.open.clear()
        async with asyncio.TaskGroup() as tasks:
            _ = tasks.create_task(world.notify())
            await cpa.arrived(1)
            await change(world, "new", minutes=2)  # a slow reload
            cpa.open.set()
        # The least time between two requests has passed, so there is nothing to wait for.
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD] * 2
        assert await world.notify(1) == 0  # the first of the retry times
        assert cpa.requests == [RELOAD] * 3

    with_cpa(tmp_path, test)


def test_ntf_1_a_clock_that_is_set_back_does_not_hold_up_reloads(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        await start(world)
        world.now -= timedelta(days=1)
        world.set_back = 24 * 3600
        await change(world, "new", minutes=1)
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD] * 2

    with_cpa(tmp_path, test)


def test_ntf_4_failures_are_retried_less_and_less_often(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.answer = {}
        await start(world)
        # Calls that were stopped in between start the retry times again.
        cpa.status = 404
        assert await world.notify(1) == 0
        cpa.status = 200
        for _ in range(60):
            _ = await world.notify(1)
        cpa.requests.clear()
        for minutes in (1, 2, 5, 15, 15):
            before = len(cpa.requests)
            assert await world.notify(minutes - 0.5) == 30
            assert len(cpa.requests) == before
            assert await world.notify(0.5) == 0
            assert len(cpa.requests) == before + 1
        assert current_problems(world.service) == ["cpa_unreachable"]
        # A new publication does not wait for the next retry.
        await change(world, "new", minutes=1)
        cpa.answer = catalogs()
        assert await world.notify() == 0
        await assert_idle(world)
        assert len(cpa.requests) == 6
        assert not current_problems(world.service)

    with_cpa(tmp_path, test)


def test_ntf_5_a_cpa_that_reads_elsewhere_is_asked_again_after_a_publication(
    tmp_path: Path,
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.answer = catalogs(catalog={"refreshed": False, "skipped": True})
        await start(world)
        await assert_idle(world)
        assert current_problems(world.service) == ["cpa_not_configured"]
        await change(world, "new")
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD] * 2

    with_cpa(tmp_path, test)


@pytest.mark.parametrize("failing", [None, "/primary/metadata"])
def test_5_2_the_startup_reload_follows_the_first_polls(
    tmp_path: Path, failing: str | None
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        _ = await world.check()
        assert await world.notify() == 0
        if failing is not None:
            del world.fake.documents[failing]
        # The snapshots are published at once, and nothing that the polls bring is new.
        service = world.restart()
        service.sources.restore()
        service.builder.build()
        for poll in (service.sources.general, service.sources.client, service.sources.metadata):
            async with open_session() as session:
                _ = await poll.check(session)
            assert await world.notify() == 1
        async with open_session() as session:
            _ = await service.sources.check_ultra(session)
        assert cpa.requests == [RELOAD]
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD] * 2

    with_cpa(tmp_path, test)


def test_5_2_a_running_service_reloads_once_with_everything(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        async def sleep(seconds: float) -> None:
            await asyncio.sleep(0.02 if seconds <= 2 else 60)

        world.fake.documents["/primary/metadata"] = metadata(anthropic=[model("claude-new")])
        service = world.restart(Clock(sleep=sleep))
        async with asyncio.timeout(5), service.running():
            await cpa.arrived(1)
            assert "claude-new" in world.served("claude")
            await asyncio.sleep(0.2)
        assert cpa.requests == [RELOAD]

    with_cpa(tmp_path, test)


def test_5_2_a_poll_that_breaks_counts_as_failed(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        async def sleep(seconds: float) -> None:
            await asyncio.sleep(0.02 if seconds <= 2 else 60)

        service = world.restart(Clock(sleep=sleep))
        with patch.object(service.sources, "check_ultra", side_effect=RuntimeError):
            async with asyncio.timeout(5), service.running():
                await cpa.arrived(1)

    with_cpa(tmp_path, test)


def test_5_2_an_unreachable_general_catalog_does_not_hold_up_the_client_catalog(
    tmp_path: Path,
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        del world.fake.documents["/primary/general"]
        _ = await world.check()
        assert world.service.builder.publication.client is not None
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD]

    with_cpa(tmp_path, test)


def test_5_2_the_startup_reload_waits_for_the_build_with_the_results(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        service = world.service
        with patch.object(service.builder, "build"):
            _ = await world.check()  # everything has been polled, but nothing is published
        assert await world.notify() == 1
        assert not cpa.requests
        service.builder.build()
        assert await world.notify() == 0
        assert cpa.requests == [RELOAD]

    with_cpa(tmp_path, test)


@pytest.mark.parametrize("key", ["hunter2", "hunter2\nhunter2"])
def test_12_1_the_key_is_never_shown(
    tmp_path: Path, key: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level("DEBUG")
    monkeypatch.setenv("GOSSNAB_DATA_DIR", str(tmp_path))

    async def test(world: World, cpa: FakeCpa) -> None:
        source = "http://user:hunter2@gossnab/models.json?key=hunter2"
        cpa.answer = catalogs(catalog={"source": source, "refreshed": False, "error": "hunter2"})
        for accepted in ("right", "hunter2"):
            cpa.key = accepted
            service = world.restart()
            _ = await world.check()
            _ = await world.notify()
            async with AsyncTestClient(create_app(service)) as client:
                for path in ("/status", "/health"):
                    assert "hunter2" not in (await client.get(path)).text
            assert "hunter2" not in repr(service.settings)
        assert "hunter2" not in json.dumps([record.getMessage() for record in caplog.records])
        assert "hunter2" not in caplog.text

    with_cpa(tmp_path, test, key=key)
    stored = [file.read_bytes() for file in tmp_path.iterdir()]
    assert stored
    assert not any(b"hunter2" in content for content in stored)
