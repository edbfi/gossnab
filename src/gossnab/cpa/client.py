# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calls CPA, serializing groups of management requests."""

import asyncio
import logging
from contextlib import asynccontextmanager
from functools import partial
from typing import Literal
lazy from collections.abc import AsyncGenerator, Callable

from gossnab.cpa.key import CallsStoppedError, KeyGuard, Trouble
from gossnab.net.fetch import Answer, Session, call
from gossnab.sources.table import MIB
lazy from gossnab.config.settings import Cpa, Secret

PARALLEL_CALLS = 3

logger = logging.getLogger(__name__)


class Calls:
    """One group of calls, all with the same key."""

    def __init__(self, session: Session, url: str, guard: KeyGuard, key: Secret) -> None:
        self._session: Session = session
        self._url: str = url
        self._guard: KeyGuard = guard
        self._key: Secret = key
        self._slots: asyncio.Semaphore = asyncio.Semaphore(PARALLEL_CALLS)

    async def send(
        self,
        method: Literal["GET", "POST"],
        path: str,
        *,
        json: bytes | None = None,
        deadline: float,
        max_bytes: int,
    ) -> Answer:
        """Return CPA's answer, whatever its status; raise FetchError or CallsStoppedError.

        The deadline starts when one of the slots is free.
        """
        async with self._slots:
            if self._guard.trouble is not None:
                # Another call of this group has been refused in the meantime.
                raise CallsStoppedError(self._guard.trouble.reason)
            answer = await call(
                self._session,
                method,
                f"{self._url}/v8/management/{path}",
                token=self._key,
                json=json,
                deadline=deadline,
                max_bytes=max_bytes,
                check=partial(self._guard.check, self._key),
            )
            logger.debug("CPA: %s %s: status %d", method, path, answer.status)
            return answer


class Management:
    """Shared by reloads and the Codex module, which take turns."""

    def __init__(self, cpa: Cpa, monotonic: Callable[[], float]) -> None:
        self._url: str = cpa.url
        self._guard: KeyGuard = KeyGuard(cpa, monotonic)
        self._lock: asyncio.Lock = asyncio.Lock()

    @property
    def trouble(self) -> Trouble | None:
        """Why calls are stopped, if they are."""
        return self._guard.trouble

    @asynccontextmanager
    async def group(self, session: Session) -> AsyncGenerator[Calls]:
        """Allow a group of calls once nobody else makes any, or raise CallsStoppedError.

        Run parallel calls in an asyncio.TaskGroup and let CallsStoppedError leave it: that cancels
        the calls in flight, and those still waiting are never sent.
        """
        async with self._lock:
            yield Calls(session, self._url, self._guard, self._guard.admit())


async def list_models(session: Session, url: str, api_key: Secret, *, capabilities: bool) -> Answer:
    """Read the public model list for the isolated contract check, using a client key."""
    query = "?client_version=cpa" if capabilities else ""
    return await call(
        session,
        "GET",
        f"{url}/v1/models{query}",
        token=api_key,
        json=None,
        deadline=30,
        max_bytes=8 * MIB,
        check=lambda _: None,
    )
