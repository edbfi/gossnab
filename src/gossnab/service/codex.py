# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides when accounts are asked, and keeps the evidence."""

import asyncio
import logging
from datetime import timedelta
from functools import partial
lazy from collections.abc import Callable
lazy from datetime import datetime
lazy from pathlib import Path

from msgspec import structs

from gossnab.codex.evidence import NOTHING, update_evidence, without_future
from gossnab.codex.version import choose_version
from gossnab.cpa.accounts import ask_accounts
from gossnab.cpa.key import CallsStoppedError
from gossnab.net.fetch import FetchError
from gossnab.net.retry import next_wait
from gossnab.service.saving import Saver
from gossnab.storage.snapshots import load_codex, save_codex
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.codex.evidence import Evidence
lazy from gossnab.cpa.client import Management
lazy from gossnab.net.fetch import Session
lazy from gossnab.service.clock import Clock
lazy from gossnab.service.sources import Sources

# As often as CPA asks accounts for their models itself.
INTERVAL = 3 * 3600.0
WAIT_FOR_SOURCES = 2.0
WAIT_WHILE_STOPPED = 60.0

logger = logging.getLogger(__name__)


class CodexModule:
    """One pass is one step. Between passes nothing about single accounts is kept."""

    def __init__(
        self,
        management: Management,
        sources: Sources,
        directory: Path,
        *,
        configured_version: str,
        changed: Callable[[], None],
        clock: Clock,
    ) -> None:
        self.evidence: Evidence | None = None
        self.last_pass: datetime | None = None
        self.next_pass: datetime | None = None
        self.version: str | None = None
        # Why there was no pass at the last try; safe to show in /status.
        self.error: str | None = None
        self.incomplete: bool = False
        self.plan_unknown: bool = False
        self.saver: Saver[Evidence] = Saver("codex", partial(save_codex, directory))
        self._management: Management = management
        self._sources: Sources = sources
        self._directory: Path = directory
        self._configured_version: str = configured_version
        self._changed: Callable[[], None] = changed
        self._clock: Clock = clock
        self._failures: int = 0
        # A restart is no reason to ask again before this time.
        self._not_before: datetime | None = None

    @property
    def asks_npm(self) -> bool:
        """Whether the latest version on npm matters."""
        return self._configured_version == "auto"

    def restore(self) -> None:
        """Start from what an earlier run saved."""
        stored = load_codex(self._directory)
        self.saver.loaded(stored)
        self.evidence = stored and without_future(stored, self._clock.now())
        if self.evidence is not None and self.evidence.asked is not None:
            self._not_before = self.evidence.asked + timedelta(seconds=INTERVAL)

    async def step(self, session: Session) -> float:
        """Make one pass if it is possible; return the seconds until the next try."""
        # Also without a pass: a time that `restore` corrected must reach the file.
        await self.saver.store(self.evidence)
        client = self._sources.client.snapshot
        npm = self._sources.codex_version
        if client is None or (self.asks_npm and npm.next_check is None):
            return WAIT_FOR_SOURCES
        self.version = choose_version(
            self._configured_version, npm.snapshot and npm.snapshot.version, client
        )
        if self.version is None:
            self.error = "no client version is known"
            return self._schedule(WAIT_WHILE_STOPPED)
        if self._not_before is not None:
            remaining = (self._not_before - self._clock.now()).total_seconds()
            self._not_before = None
            if remaining > 0:
                # Not longer, even if the clock has been set back in the meantime.
                return self._schedule(min(remaining, INTERVAL))
        stopped = False
        try:
            await self._pass(session, client, self.version)
        except* CallsStoppedError:
            stopped = True
        except* (FetchError, ValueError) as errors:
            self._failures += 1
            self.error = f"CPA did not list its credentials: {_first(errors)}"
            logger.warning("%s", self.error)
        else:
            self._failures = 0
            self.error = None
        if stopped:
            # /status explains it, and asking again costs no request.
            self.error = "calls to CPA are stopped"
            return self._schedule(WAIT_WHILE_STOPPED)
        await self.saver.store(self.evidence)
        return self._schedule(next_wait(self._failures, INTERVAL, None, self._clock.random()))

    async def _pass(self, session: Session, client: ClientSnapshot, version: str) -> None:
        async with self._management.group(session) as calls:
            result = await ask_accounts(calls, version, self._remember_asking)
        now = self._clock.now()
        evidence = await asyncio.to_thread(
            update_evidence,
            self.evidence,
            result.outcomes,
            identifiers=result.listing.identifiers,
            client=client,
            now=now,
        )
        self.last_pass = now
        self.incomplete = bool(result.failures)
        if result.failures:
            logger.warning(
                "%d of %d Codex accounts are incomplete: %s",
                len(result.failures),
                len(result.outcomes),
                "; ".join(sorted(set(result.failures))),
            )
        self.plan_unknown = result.listing.plan_unknown > 0
        answers = len(result.outcomes) - len(result.failures)
        logger.debug("%d of %d Codex accounts answered", answers, len(result.outcomes))
        if evidence != self.evidence:
            self.evidence = evidence
            self._changed()

    async def _remember_asking(self) -> None:
        """Save the time first, so that not even an interrupted pass is repeated at once."""
        self.evidence = structs.replace(self.evidence or NOTHING, asked=self._clock.now())
        await self.saver.store(self.evidence)

    def _schedule(self, wait: float) -> float:
        self.next_pass = self._clock.now() + timedelta(seconds=wait)
        return wait


def _first(errors: BaseExceptionGroup[FetchError | ValueError]) -> BaseException:
    """Return one of the errors, however deep the groups are."""
    error = errors.exceptions[0]
    return _first(error) if isinstance(error, BaseExceptionGroup) else error
