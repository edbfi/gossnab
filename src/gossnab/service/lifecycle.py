# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts and stops everything behind the HTTP interface (5.2, ARC-5)."""

import asyncio
import logging
from contextlib import asynccontextmanager
from functools import partial
lazy from collections.abc import AsyncGenerator
lazy from datetime import datetime

from gossnab.net.fetch import open_session
from gossnab.service.builder import Builder
from gossnab.service.clock import Clock
from gossnab.service.sources import Sources, Table
from gossnab.service.supervisor import Supervisor
from gossnab.storage.lock import lock_directory
lazy from gossnab.config.settings import Settings
lazy from gossnab.net.fetch import Session

STOP_SECONDS = 5

logger = logging.getLogger(__name__)


class Service:
    """The state that the HTTP interface reads, and the tasks that change it."""

    def __init__(
        self,
        settings: Settings,
        *,
        table: Table | None = None,
        clock: Clock | None = None,
        store: bool = True,
    ) -> None:
        self.settings: Settings = settings
        self.clock: Clock = clock or Clock()
        self.started_at: datetime = self.clock.now()
        self.builder: Builder = Builder(lambda: self.sources.inputs(settings), self.clock)
        self.sources: Sources = Sources(
            settings.storage.directory if store else None,
            table=table or Table(),
            changed=self.builder.request,
            clock=self.clock,
        )
        self.tasks: list[Supervisor] = []

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        with lock_directory(self.settings.storage.directory):
            self.sources.restore()
            # Serve what an earlier run saved before asking anyone.
            self.builder.build()
            async with open_session() as session:
                self.tasks = self._supervisors(session)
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

    async def check_once(self) -> None:
        """Fetch every source once and build, without storing or serving anything (11.1)."""
        async with open_session() as session:
            # First, because the Ultra page is judged by it.
            _ = await self.sources.general.check(session)
            async with asyncio.TaskGroup() as group:
                _ = group.create_task(self.sources.client.check(session))
                _ = group.create_task(self.sources.metadata.check(session))
                _ = group.create_task(self.sources.check_ultra(session))
        self.builder.build()

    def _supervisors(self, session: Session) -> list[Supervisor]:
        sources = self.sources
        steps = {
            sources.general.source.name: partial(sources.general.check, session),
            sources.client.source.name: partial(sources.client.check, session),
            sources.metadata.source.name: partial(sources.metadata.check, session),
            sources.ultra.source.name: partial(sources.check_ultra, session),
            "builder": self.builder.step,
        }
        return [Supervisor(name, step, self.clock) for name, step in steps.items()]
