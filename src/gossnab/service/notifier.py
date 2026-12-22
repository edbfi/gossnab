# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides when to ask CPA for a reload (NTF-1, NTF-2, NTF-4)."""

import asyncio
import logging
from datetime import timedelta
lazy from collections.abc import Callable
lazy from datetime import datetime

from gossnab.cpa.key import CallsStoppedError
from gossnab.cpa.reload import Reload, reload
lazy from gossnab.cpa.client import Management
lazy from gossnab.net.fetch import Session
lazy from gossnab.service.clock import Clock

# The least time between two requests, and between two looks at the key while calls are stopped.
PACE = timedelta(minutes=1)
RETRIES = [timedelta(minutes=minutes) for minutes in (1, 2, 5, 15)]
WAIT_FOR_START = 1.0

logger = logging.getLogger(__name__)


class Notifier:
    """`ready` tells whether what is published includes the first poll of every source (5.2)."""

    def __init__(
        self,
        management: Management,
        *,
        ready: Callable[[], bool],
        client_catalog: bool,
        clock: Clock,
    ) -> None:
        # The result of the last request; None before the first and when none was allowed.
        self.result: Reload | None = None
        self.last_success: datetime | None = None
        self._management: Management = management
        self._ready: Callable[[], bool] = ready
        self._client_catalog: bool = client_catalog
        self._clock: Clock = clock
        self._started: bool = False
        self._pending: asyncio.Event = asyncio.Event()
        # Whether the publication has changed since the last request.
        self._news: bool = False
        self._failures: int = 0
        self._earliest: datetime = clock.now()
        self._due: datetime = self._earliest

    def published(self) -> None:
        """Ask for a reload because the publication changed. It replaces an older one."""
        self._news = True
        self._failures = 0
        self._due = self._earliest
        self._pending.set()

    async def step(self, session: Session) -> float:
        """Send at most one request; return the seconds until the next look."""
        if not self._started:
            if not self._ready():
                return WAIT_FOR_START
            self._started = True
            self._pending.set()
        _ = await self._pending.wait()
        now = self._clock.now()
        # A longer time than any wait means that the clock has been set back.
        if now < self._due <= now + RETRIES[-1]:
            # A new publication may come during a long wait, so look again within a minute.
            return min(self._due - now, PACE).total_seconds()
        await self._reload(session)
        return 0

    async def _reload(self, session: Session) -> None:
        try:
            async with self._management.group(session) as calls:
                # Only now, as others may have used CPA for minutes: the request covers whatever
                # was published until here.
                self._news = False
                self._pace()
                self.result = await reload(calls, client_catalog=self._client_catalog)
        except CallsStoppedError:
            self._pace()
            self._failures = 0
            self.result = None
            return
        if self.result.problem == "cpa_unreachable":
            logger.warning("CPA has not reloaded: %s", self.result.error)
            if not self._news:  # a newer publication has its own times (NTF-4)
                self._due = self._clock.now() + RETRIES[min(self._failures, len(RETRIES) - 1)]
                self._failures += 1
            return
        if self.result.problem is None:
            self.last_success = self._clock.now()
            logger.info("CPA has reloaded")
        else:
            logger.warning("%s", self.result.error)
        if not self._news:
            self._pending.clear()

    def _pace(self) -> None:
        self._earliest = self._due = self._clock.now() + PACE
