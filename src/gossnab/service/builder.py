# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides when to build, and publishes the result (ARC-2, ARC-3)."""

import asyncio
import logging
from contextlib import suppress
lazy from collections.abc import Callable
lazy from datetime import datetime

from gossnab.assembly.build import build
from gossnab.service.publication import Publication, renew
lazy from gossnab.assembly.build import Inputs
lazy from gossnab.assembly.report import Report
lazy from gossnab.service.clock import Clock

COALESCE_SECONDS = 2.0
# Deadlines are times of day, but waiting is not: look again now and then.
LONGEST_WAIT = 3600.0

logger = logging.getLogger(__name__)


class Builder:
    def __init__(
        self, inputs: Callable[[], Inputs], clock: Clock, *, published: Callable[[], None]
    ) -> None:
        self.publication: Publication = Publication()
        self.report: Report | None = None
        self.failed: bool = False
        self._inputs: Callable[[], Inputs] = inputs
        self._clock: Clock = clock
        self._published: Callable[[], None] = published
        self._pending: asyncio.Event = asyncio.Event()
        self._deadline: datetime | None = None

    def request(self) -> None:
        """Ask for a build because a snapshot changed."""
        self._pending.set()

    @property
    def pending(self) -> bool:
        """Whether a snapshot has changed since the last build."""
        return self._pending.is_set()

    async def step(self) -> float:
        """Build once for all changes within 2 seconds, or when a deadline has come."""
        with suppress(TimeoutError):
            async with asyncio.timeout(self._until_deadline()):
                _ = await self._pending.wait()
        if self._pending.is_set():
            await self._clock.sleep(COALESCE_SECONDS)
        elif self._until_deadline() > 0:
            return 0
        self.build()
        return 0

    def build(self) -> None:
        self.failed = True  # unless it gets to the end
        inputs = self._inputs()
        result = build(inputs)
        if result.failure is not None:
            logger.error("building without additions", exc_info=result.failure)
        previous = self.publication
        self.publication = Publication(
            general=renew(previous.general, result.general, inputs.now),
            client=renew(previous.client, result.client, inputs.now),
        )
        self.report = result.report
        self.failed = result.failure is not None
        self._deadline = result.deadline
        if self.publication != previous:
            logger.info("published a new revision")
            self._published()
        # Cleared last: a build that fails is still wanted.
        self._pending.clear()

    def _until_deadline(self) -> float:
        if self._deadline is None:
            return LONGEST_WAIT
        remaining = (self._deadline - self._clock.now()).total_seconds()
        return min(max(remaining, 0), LONGEST_WAIT)
