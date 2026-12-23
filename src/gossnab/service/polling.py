# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeps the snapshot of one source up to date."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Protocol
lazy from collections.abc import Callable, Mapping

from gossnab.net.fetch import FetchError, fetch
from gossnab.net.retry import LONGEST_RETRY_AFTER, next_wait
from gossnab.service.saving import Saver
lazy from gossnab.net.fetch import Session
lazy from gossnab.service.clock import Clock
lazy from gossnab.sources.table import Source

FAILURES_BEFORE_MIRROR = 3
LONGEST_REASON = 200

logger = logging.getLogger(__name__)


class Held(Protocol):
    @property
    def reason(self) -> str: ...


class Snapshot(Protocol):
    @property
    def validator(self) -> str | None: ...
    @property
    def holds(self) -> Mapping[str, Held]: ...


type Read[S] = Callable[[S | None, bytes, str | None, datetime], S]


class Poller[S: Snapshot]:
    """Fetches, judges and saves. A `Read` raises ValueError to reject a document.

    `reader` makes one for each host, so that what one host sends does not affect the other.
    """

    def __init__(
        self,
        source: Source,
        *,
        reader: Callable[[], Read[S]],
        mirror_reader: Read[S] | None = None,
        save: Callable[[S], None],
        changed: Callable[[], None],
        clock: Clock,
    ) -> None:
        self.source: Source = source
        self.saver: Saver[S] = Saver(source.name, save)
        self.snapshot: S | None = None
        self.last_check: datetime | None = None
        self.last_success: datetime | None = None
        self.next_check: datetime | None = None
        self.error: str | None = None
        self._read: Read[S] = reader()
        self._read_mirror: Read[S] = mirror_reader or reader()
        self._changed: Callable[[], None] = changed
        self._clock: Clock = clock
        self._failures: int = 0
        self._unreachable: int = 0
        self._mirror_from: datetime | None = None

    def restore(self, snapshot: S | None) -> None:
        """Start from what an earlier run saved."""
        self.snapshot = snapshot
        self.saver.loaded(snapshot)

    async def check(self, session: Session) -> float:
        """Check the source once; return the seconds until the next check."""
        self.last_check = self._clock.now()
        retry_after = None
        try:
            validator = None if self.snapshot is None else self.snapshot.validator
            await self._update(session, self.source.url, validator, self._read)
        except (FetchError, ValueError) as error:
            self._failures += 1
            self.error = str(error)[:LONGEST_REASON]
            # A document we reject says nothing against the primary, and the mirror may be older.
            self._unreachable = self._unreachable + 1 if isinstance(error, FetchError) else 0
            retry_after = error.retry_after if isinstance(error, FetchError) else None
            logger.warning("%s: %s", self.source.name, self.error)
            await self._try_mirror(session)
        else:
            self._failures = self._unreachable = 0
            self.error = None
        await self.saver.store(self.snapshot)
        wait = next_wait(self._failures, self.source.interval, retry_after, self._clock.random())
        self.next_check = self._clock.now() + timedelta(seconds=wait)
        return wait

    async def _try_mirror(self, session: Session) -> None:
        # Not at the first failure: the mirror may be older than what is served already.
        due = self.snapshot is None or self._unreachable >= FAILURES_BEFORE_MIRROR
        asked_to_wait = self._mirror_from is not None and self._clock.now() < self._mirror_from
        if self.source.mirror is None or not due or asked_to_wait:
            return
        try:
            await self._update(session, self.source.mirror, None, self._read_mirror)
        except (FetchError, ValueError) as error:
            logger.warning("%s: mirror: %s", self.source.name, str(error)[:LONGEST_REASON])
            if isinstance(error, FetchError) and error.retry_after is not None:
                seconds = min(error.retry_after, LONGEST_RETRY_AFTER)
                self._mirror_from = self._clock.now() + timedelta(seconds=seconds)

    async def _update(
        self, session: Session, url: str, validator: str | None, read: Read[S]
    ) -> None:
        download = await fetch(
            session,
            url,
            deadline=self.source.deadline,
            max_bytes=self.source.max_bytes,
            etag=validator,
        )
        now = self._clock.now()
        size = "unchanged" if download is None else f"{len(download.body)} bytes"
        logger.debug("%s: %s", self.source.name, size)
        if download is not None:
            # An ETag is only good for the host that issued it.
            etag = download.etag if url == self.source.url else None
            # A large document takes long enough to hold up requests.
            snapshot = await asyncio.to_thread(read, self.snapshot, download.body, etag, now)
            if snapshot != self.snapshot:
                self._log_change(snapshot, mirror=url != self.source.url)
                self.snapshot = snapshot
                self._changed()
        self.last_success = now

    def _log_change(self, snapshot: S, *, mirror: bool) -> None:
        if mirror:
            logger.warning("%s: using the mirror's copy", self.source.name)
        before: Mapping[str, Held] = self.snapshot.holds if self.snapshot else {}
        for name in snapshot.holds.keys() - before.keys():
            reason = snapshot.holds[name].reason
            logger.warning("%s: keeping the previous %s: %s", self.source.name, name, reason)
        for name in before.keys() - snapshot.holds.keys():
            logger.info("%s: %s is up to date again", self.source.name, name)
