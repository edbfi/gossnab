# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio

import pytest

from gossnab.service.clock import Clock
from gossnab.service.supervisor import Supervisor


def test_arc_4_a_failing_task_is_retried_ever_more_slowly() -> None:
    waits: list[float] = []
    failing: list[bool] = []
    steps = 0

    async def step() -> float:
        nonlocal steps
        steps += 1
        if steps <= 10 or steps == 12:
            raise RuntimeError
        return 7

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        failing.append(supervisor.failing)
        if len(waits) == 13:
            raise asyncio.CancelledError

    supervisor = Supervisor("test", step, Clock(sleep=sleep))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(supervisor.run())
    assert waits == [1, 2, 4, 8, 16, 32, 64, 128, 256, 300, 7, 1, 7]
    assert failing == [True] * 10 + [False, True, False]
