# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts and stops everything behind the HTTP interface (5.2, ARC-5)."""

import asyncio
import logging
from contextlib import asynccontextmanager
from functools import partial
lazy from collections.abc import AsyncGenerator
lazy from datetime import datetime
lazy from pathlib import Path

from gossnab.net.fetch import open_session
from gossnab.service.builder import Builder
from gossnab.service.clock import Clock
from gossnab.service.polling import Poller
from gossnab.service.supervisor import Supervisor
from gossnab.sources import table
from gossnab.sources.official import GeneralReader, read_client
from gossnab.storage.lock import lock_directory
from gossnab.storage.snapshots import load_client, load_general, save_client, save_general
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.sources.table import Source

STOP_SECONDS = 5

logger = logging.getLogger(__name__)


class Service:
    """The state that the HTTP interface reads, and the tasks that change it."""

    def __init__(
        self,
        directory: Path,
        *,
        general: Source = table.GENERAL,
        client: Source = table.CLIENT,
        clock: Clock | None = None,
    ) -> None:
        self.clock: Clock = clock or Clock()
        self.started_at: datetime = self.clock.now()
        self.builder: Builder = Builder(self._snapshots, self.clock)
        self.general: Poller[GeneralSnapshot] = Poller(
            general,
            reader=GeneralReader,
            save=partial(save_general, directory),
            changed=self.builder.request,
            clock=self.clock,
        )
        self.client: Poller[ClientSnapshot] = Poller(
            client,
            reader=lambda: read_client,
            save=partial(save_client, directory),
            changed=self.builder.request,
            clock=self.clock,
        )
        self.tasks: list[Supervisor] = []
        self._directory: Path = directory

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        with lock_directory(self._directory):
            self.general.restore(load_general(self._directory))
            self.client.restore(load_client(self._directory))
            # Serve what an earlier run saved before asking anyone.
            self.builder.build()
            async with open_session() as session:
                self.tasks = [
                    Supervisor(
                        self.general.source.name, partial(self.general.check, session), self.clock
                    ),
                    Supervisor(
                        self.client.source.name, partial(self.client.check, session), self.clock
                    ),
                    Supervisor("builder", self.builder.step, self.clock),
                ]
                running = [asyncio.create_task(task.run(), name=task.name) for task in self.tasks]
                try:
                    yield
                finally:
                    for task in running:
                        _ = task.cancel()
                    _, late = await asyncio.wait(running, timeout=STOP_SECONDS)
                    if late:
                        names = ", ".join(sorted(task.get_name() for task in late))
                        logger.warning("still waiting for %s", names)
                        # Leaving would unlock the directory during a write. Granian ends the
                        # process if this takes too long.
                        _ = await asyncio.wait(late)

    def _snapshots(self) -> tuple[GeneralSnapshot | None, ClientSnapshot | None]:
        return self.general.snapshot, self.client.snapshot
