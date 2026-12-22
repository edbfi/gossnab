# SPDX-License-Identifier: AGPL-3.0-or-later
"""Supplies time and randomness, so that tests can control both."""

import asyncio
import random
import time
from datetime import UTC, datetime
lazy from collections.abc import Awaitable, Callable

from msgspec import Struct


def _now() -> datetime:
    return datetime.now(UTC)


class Clock(Struct, frozen=True, kw_only=True):
    now: Callable[[], datetime] = _now
    # Seconds for measuring waits, which a correction of the time of day must not change.
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    random: Callable[[], float] = random.random
