# SPDX-License-Identifier: AGPL-3.0-or-later
"""Supplies time and randomness, so that tests can control both."""

import asyncio
import random
from datetime import UTC, datetime
lazy from collections.abc import Awaitable, Callable

from msgspec import Struct


def _now() -> datetime:
    return datetime.now(UTC)


class Clock(Struct, frozen=True, kw_only=True):
    now: Callable[[], datetime] = _now
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    random: Callable[[], float] = random.random
