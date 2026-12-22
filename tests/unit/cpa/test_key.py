# SPDX-License-Identifier: AGPL-3.0-or-later
import os
from datetime import UTC, datetime, timedelta
lazy from pathlib import Path

import pytest

from gossnab.config.settings import Cpa, Secret
from gossnab.cpa.key import CallsStoppedError, KeyGuard, read_key_file

URL = "http://cpa:8317"


class Time:
    def __init__(self) -> None:
        self.now: datetime = datetime(2026, 12, 1, tzinfo=UTC)


def refused(guard: KeyGuard) -> str | None:
    """Return the code if no call is allowed."""
    try:
        _ = guard.admit()
    except CallsStoppedError:
        assert guard.trouble is not None
        return guard.trouble.code
    assert guard.trouble is None
    return None


def answered(guard: KeyGuard, status: int) -> None:
    """Make one call that CPA answers with a status that stops all calls."""
    key = guard.admit()
    with pytest.raises(CallsStoppedError):
        guard.check(key, status)


@pytest.mark.parametrize("content", ["hunter2", "hunter2\n", "hunter2\r\n"])
def test_cfg_4_one_trailing_newline_is_not_part_of_the_key(tmp_path: Path, content: str) -> None:
    file = tmp_path / "key"
    _ = file.write_text(content, newline="")
    assert read_key_file(file).reveal() == "hunter2"


@pytest.mark.parametrize(
    "content",
    [None, b"", b"\n", b" \n", b"hunter2\n\n", b"hunter2\nhunter2", b"hunter2\0", b"hunter2\xff"],
)
def test_key_4_an_unusable_file_allows_no_call(tmp_path: Path, content: bytes | None) -> None:
    file = tmp_path / "key"
    if content is not None:
        _ = file.write_bytes(content)
    guard = KeyGuard(Cpa(url=URL, key_file=file), lambda: Time().now)
    assert refused(guard) == "cpa_key_unusable"
    assert "hunter2" not in repr(guard.trouble)
    _ = file.write_text("corrected")
    assert guard.admit().reveal() == "corrected"


def test_key_1_a_rejected_key_is_not_used_again(tmp_path: Path) -> None:
    file, time = tmp_path / "key", Time()
    _ = file.write_text("old")
    guard = KeyGuard(Cpa(url=URL, key_file=file), lambda: time.now)
    answered(guard, 401)
    time.now += timedelta(days=365)
    assert refused(guard) == "cpa_auth_rejected"
    file.unlink()
    assert refused(guard) == "cpa_key_unusable"
    _ = file.write_text("old\n")
    assert refused(guard) == "cpa_auth_rejected"
    _ = file.write_text("new")
    assert refused(guard) is None
    _ = file.write_text("old")  # a change as well; CPA may have changed back too
    assert refused(guard) is None


def test_key_1_a_rejected_key_stays_rejected_while_calls_wait(tmp_path: Path) -> None:
    file, time = tmp_path / "key", Time()
    _ = file.write_text("old")
    guard = KeyGuard(Cpa(url=URL, key_file=file), lambda: time.now)
    answered(guard, 401)
    # A second call was under way, and CPA has blocked the address by then.
    with pytest.raises(CallsStoppedError):
        guard.check(Secret("old"), 403)
    _ = file.write_text("new")
    assert refused(guard) == "cpa_unreachable"
    _ = file.write_text("old")
    time.now += timedelta(minutes=36)
    assert refused(guard) == "cpa_auth_rejected"


def test_key_4_only_a_regular_file_is_opened(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "key")
    guard = KeyGuard(Cpa(url=URL, key_file=tmp_path / "key"), lambda: Time().now)
    assert refused(guard) == "cpa_key_unusable"


def test_key_1_a_rejected_key_from_the_environment_stops_calls_for_good() -> None:
    time = Time()
    guard = KeyGuard(Cpa(url=URL, key=Secret("k")), lambda: time.now)
    answered(guard, 401)
    time.now += timedelta(days=365)
    assert refused(guard) == "cpa_auth_rejected"


@pytest.mark.parametrize(("status", "minutes"), [(403, 35), (404, 60)])
def test_key_2_and_3_waiting_time(status: int, minutes: int) -> None:
    time = Time()
    guard = KeyGuard(Cpa(url=URL, key=Secret("k")), lambda: time.now)
    answered(guard, status)
    time.now += timedelta(minutes=minutes, seconds=-1)
    assert refused(guard) == "cpa_unreachable"
    time.now += timedelta(seconds=1)
    assert refused(guard) is None
    answered(guard, status)
    time.now -= timedelta(days=1)  # the clock is corrected
    assert refused(guard) is None


@pytest.mark.parametrize("status", [200, 302, 400, 500, 502])
def test_key_1_other_answers_do_not_stop_calls(status: int) -> None:
    guard = KeyGuard(Cpa(url=URL, key=Secret("k")), lambda: Time().now)
    guard.check(guard.admit(), status)
    assert refused(guard) is None
