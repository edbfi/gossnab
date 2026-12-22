# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime

import pytest

from gossnab.net.retry import next_wait, parse_retry_after

MINUTE = 60.0
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("failures", "interval", "retry_after", "expected"),
    [
        (0, 5, None, 5),
        (1, 60, None, 1),
        (2, 60, None, 2),
        (3, 60, None, 5),
        (4, 60, None, 10),
        (100, 60, None, 10),
        (4, 5, None, 5),  # the interval is shorter
        (1, 5, 30, 30),
        (4, 60, 2, 10),  # Retry-After never shortens a wait
        (1, 5, 600, 60),  # honoured up to an hour
    ],
)
def test_the_wait_before_the_next_request(
    failures: int, interval: float, retry_after: float | None, expected: float
) -> None:
    asked = None if retry_after is None else retry_after * MINUTE
    waits = [next_wait(failures, interval * MINUTE, asked, random) for random in (0, 0.5, 1)]
    # Jitter must not undercut Retry-After.
    factors = (0.9, 1, 1.1) if retry_after is None or retry_after < expected else (1, 1.05, 1.1)
    assert waits == pytest.approx([expected * MINUTE * factor for factor in factors])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("120", 120),
        ("0", 0),
        ("Tue, 22 Dec 2026 12:02:00 GMT", 120),
        ("Tuesday, 22-Dec-26 12:02:00 GMT", 120),
        ("Tue Dec 22 12:02:00 2026", 120),
        ("Tue, 22 Dec 2026 11:00:00 GMT", 0),
        ("", None),
        ("-5", None),
        ("1.5", None),
        ("soon", None),
        ("9" * 5000, None),
        ("Tue, 99 Dec 2026 12:02:00 GMT", None),
        (f"Tue, 22 Dec {'9' * 30} 12:02:00 GMT", None),
    ],
)
def test_retry_after_forms(text: str, expected: float | None) -> None:
    assert parse_retry_after(text, NOW) == expected
