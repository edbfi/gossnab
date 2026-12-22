# SPDX-License-Identifier: AGPL-3.0-or-later
"""Groups of calls to a fake CPA, as reloads and the Codex module make them."""

import asyncio
from datetime import UTC, datetime
lazy from collections.abc import Awaitable, Callable

import pytest
from tests.support.cpa import FakeCpa, fake_cpa

from gossnab.config.settings import Cpa, Secret
from gossnab.cpa.client import Calls, Management
from gossnab.cpa.key import CallsStoppedError
from gossnab.net.fetch import open_session
lazy from gossnab.net.fetch import Answer, Session


async def send(calls: Calls) -> Answer:
    return await calls.send("GET", "credentials", deadline=5, max_bytes=1000)


def with_key(key: str, test: Callable[[FakeCpa, Management, Session], Awaitable[None]]) -> FakeCpa:
    async def run() -> FakeCpa:
        async with asyncio.timeout(8), fake_cpa() as cpa, open_session() as session:
            management = Management(
                Cpa(url=f"{cpa.url}/prefix", key=Secret(key)), lambda: datetime.now(UTC)
            )
            await test(cpa, management, session)
            return cpa

    return asyncio.run(run())


def test_key_5_groups_take_turns() -> None:
    async def test(cpa: FakeCpa, management: Management, session: Session) -> None:
        async def group() -> None:
            async with management.group(session) as calls:
                for _ in range(2):
                    _ = await send(calls)

        cpa.open.clear()
        both = asyncio.gather(group(), group())
        await cpa.arrived(1)
        await asyncio.sleep(0.05)  # the other group's call would arrive by now
        assert len(cpa.requests) == 1
        cpa.open.set()
        _ = await both
        assert cpa.requests == ["GET /prefix/v8/management/credentials"] * 4
        assert cpa.most_at_once == 1

    _ = with_key("right", test)


def test_key_5_three_calls_at_once() -> None:
    async def test(cpa: FakeCpa, management: Management, session: Session) -> None:
        cpa.open.clear()
        async with management.group(session) as calls, asyncio.TaskGroup() as tasks:
            for _ in range(9):
                _ = tasks.create_task(send(calls))
            await cpa.arrived(3)
            await asyncio.sleep(0.05)  # a fourth would arrive by now
            cpa.open.set()

    cpa = with_key("right", test)
    assert (len(cpa.requests), cpa.most_at_once) == (9, 3)


def test_key_1_a_key_that_is_changed_midway_stops_everything() -> None:
    async def test(cpa: FakeCpa, management: Management, session: Session) -> None:
        async def group() -> None:
            async with management.group(session) as calls, asyncio.TaskGroup() as tasks:
                for _ in range(9):
                    _ = tasks.create_task(send(calls))

        cpa.open.clear()
        first, second = asyncio.create_task(group()), asyncio.create_task(group())
        await cpa.arrived(3)
        cpa.key = "changed"
        cpa.open.set()
        with pytest.raises(ExceptionGroup) as stopped:
            await first
        assert stopped.group_contains(CallsStoppedError)
        with pytest.raises(CallsStoppedError):
            await second

    cpa = with_key("right", test)
    assert len(cpa.requests) == 3  # CPA blocks an address after 5


def test_key_1_a_refused_call_ends_the_group_even_if_the_error_is_ignored() -> None:
    async def test(_cpa: FakeCpa, management: Management, session: Session) -> None:
        async with management.group(session) as calls:
            for _ in range(2):
                with pytest.raises(CallsStoppedError):
                    _ = await send(calls)

    assert len(with_key("wrong", test).requests) == 1
