# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides when to build, and publishes the result (ARC-2, ARC-3)."""

import asyncio
import logging
lazy from collections.abc import Callable

from gossnab.catalog.general import assemble
from gossnab.service.publication import Publication, renew
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.service.clock import Clock

COALESCE_SECONDS = 2.0

logger = logging.getLogger(__name__)


class Builder:
    def __init__(
        self,
        snapshots: Callable[[], tuple[GeneralSnapshot | None, ClientSnapshot | None]],
        clock: Clock,
    ) -> None:
        self.publication: Publication = Publication()
        self._snapshots: Callable[[], tuple[GeneralSnapshot | None, ClientSnapshot | None]] = (
            snapshots
        )
        self._clock: Clock = clock
        self._pending: asyncio.Event = asyncio.Event()

    def request(self) -> None:
        """Ask for a build because a snapshot changed."""
        self._pending.set()

    async def step(self) -> float:
        """Wait for a change, then build once for everything that changes within 2 seconds."""
        _ = await self._pending.wait()
        await self._clock.sleep(COALESCE_SECONDS)
        self.build()
        return 0

    def build(self) -> None:
        general, client = self._snapshots()
        now = self._clock.now()
        previous = self.publication
        self.publication = Publication(
            general=renew(previous.general, general and assemble(general.sections), now),
            client=renew(previous.client, client and bytes(client.document), now),
        )
        # Cleared last: a build that fails is still wanted.
        self._pending.clear()
        if self.publication != previous:
            logger.info("published a new revision")
