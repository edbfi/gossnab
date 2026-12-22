# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeps one background task running whatever happens in it."""

import logging
lazy from collections.abc import Awaitable, Callable

from gossnab.service.logs import TRACE
lazy from gossnab.service.clock import Clock

FIRST_DELAY = 1.0
LONGEST_DELAY = 300.0

logger = logging.getLogger(__name__)


class Supervisor:
    """Runs a step again and again; the step returns the seconds until the next one."""

    def __init__(self, name: str, step: Callable[[], Awaitable[float]], clock: Clock) -> None:
        self.name: str = name
        self.failing: bool = False
        self._step: Callable[[], Awaitable[float]] = step
        self._clock: Clock = clock

    async def run(self) -> None:
        delay = FIRST_DELAY
        while True:
            try:
                wait = await self._step()
            except Exception:
                logger.exception("%s failed; next attempt in %g seconds", self.name, delay)
                self.failing = True
                wait, delay = delay, min(delay * 2, LONGEST_DELAY)
            else:
                self.failing = False
                delay = FIRST_DELAY
            logger.log(TRACE, "%s: next step in %g seconds", self.name, wait)
            await self._clock.sleep(wait)
