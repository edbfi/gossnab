# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts and stops everything behind the HTTP interface."""

import asyncio
import logging
from contextlib import asynccontextmanager
from functools import partial
lazy from collections.abc import AsyncGenerator
lazy from datetime import datetime

from gossnab.codex.accounts import is_active
from gossnab.cpa.client import Management
from gossnab.net.fetch import open_session
from gossnab.service.builder import Builder
from gossnab.service.clock import Clock
from gossnab.service.codex import CodexModule
from gossnab.service.logs import log_file
from gossnab.service.notifier import Notifier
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
        self.management: Management | None = (
            None if settings.cpa is None else Management(settings.cpa, self.clock.monotonic)
        )
        self.notifier: Notifier | None = self.management and Notifier(
            self.management,
            ready=self._first_polls_published,
            client_catalog=is_active(settings),
            clock=self.clock,
        )
        self.builder: Builder = Builder(
            lambda: self.sources.inputs(settings, self.codex and self.codex.evidence),
            self.clock,
            published=self.notifier.published if self.notifier else lambda: None,
        )
        self.sources: Sources = Sources(
            settings.storage.directory if store else None,
            table=table or Table(),
            changed=self.builder.request,
            clock=self.clock,
        )
        self.codex: CodexModule | None = None
        if self.management is not None and is_active(settings) and store:
            self.codex = CodexModule(
                self.management,
                self.sources,
                settings.storage.directory,
                configured_version=settings.codex.client_version,
                changed=self.builder.request,
                clock=self.clock,
            )
        self.tasks: list[Supervisor] = []

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        directory = self.settings.storage.directory
        with lock_directory(directory), log_file(self.settings.log, directory):
            self.sources.restore()
            if self.codex is not None:
                self.codex.restore()
                logger.info(
                    "the Codex module is active: it asks every connected account for its models "
                    + "every three hours; [codex] enabled = false switches it off"
                )
            else:
                logger.info("the Codex module is not active")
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
        """Fetch every source once and build, without storing or serving anything."""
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
        if self.codex is not None:
            if self.codex.asks_npm:
                version = sources.codex_version
                steps[version.source.name] = partial(version.check, session)
            steps["codex"] = partial(self.codex.step, session)
        if self.notifier is not None:
            steps["reload"] = partial(self.notifier.step, session)
        return [Supervisor(name, step, self.clock) for name, step in steps.items()]

    def _first_polls_published(self) -> bool:
        """Tell whether every source has been polled and the results are published."""
        sources = self.sources
        # A poll that ended in an unexpected error has failed too.
        broken = {task.name for task in self.tasks if task.failing}
        polled = {
            poller.source.name: poller.next_check is not None or poller.source.name in broken
            for poller in (
                sources.general,
                sources.client,
                sources.metadata,
                sources.ultra,
                sources.codex_version,
            )
        }
        if sources.general.snapshot is None:
            # The Ultra page is not polled before there is an official catalog.
            del polled[sources.ultra.source.name]
        if self.codex is None or not self.codex.asks_npm:
            del polled[sources.codex_version.source.name]
        return all(polled.values()) and not self.builder.pending
