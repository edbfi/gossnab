# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides how long to wait before the next request to a source (SRC-4)."""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

BACKOFF = (60.0, 120.0, 300.0, 600.0)
LONGEST_RETRY_AFTER = 3600.0
JITTER = 0.1


def next_wait(failures: int, interval: float, retry_after: float | None, random: float) -> float:
    """Return seconds, given the consecutive failures and a random number from 0 to 1.

    Jitter only lengthens Retry-After: it is the least the server asks for, and coming back
    early can extend a rate limit.
    """
    wait = min(BACKOFF[min(failures, len(BACKOFF)) - 1], interval) if failures else interval
    wait *= 1 - JITTER + 2 * JITTER * random
    if retry_after is None:
        return wait
    return max(wait, min(retry_after, LONGEST_RETRY_AFTER) * (1 + JITTER * random))


def parse_retry_after(text: str, now: datetime) -> float | None:
    """Return the seconds a Retry-After header asks for, or None if it makes no sense."""
    if re.fullmatch(r"[0-9]{1,9}", text):
        return float(text)
    try:
        date = parsedate_to_datetime(text)
    except ValueError, OverflowError:
        return None
    if date.tzinfo is None:  # the old asctime form, which is in UTC too
        date = date.replace(tzinfo=UTC)
    return max(0.0, (date - now).total_seconds())
