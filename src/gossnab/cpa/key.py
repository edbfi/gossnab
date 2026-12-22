# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides whether CPA may be called, and with which key (9.1)."""

import logging
from datetime import timedelta
from typing import Literal
lazy from collections.abc import Callable
lazy from datetime import datetime
lazy from pathlib import Path

from msgspec import Struct

from gossnab.config.keys import parse_key
lazy from gossnab.config.settings import Cpa, Secret

# CPA blocks an address for 30 minutes after 5 failed logins (KEY-2).
FORBIDDEN_WAIT = timedelta(minutes=35)
UNAVAILABLE_WAIT = timedelta(hours=1)

logger = logging.getLogger(__name__)


class Trouble(Struct, frozen=True, kw_only=True):
    """Why no calls are made. The reason is safe to show in /status."""

    code: Literal["cpa_key_unusable", "cpa_auth_rejected", "cpa_unreachable"]
    reason: str


REJECTED = Trouble(code="cpa_auth_rejected", reason="CPA rejected the management key")


class CallsStoppedError(Exception):
    """CPA must not be called at the moment. Asking again every minute is free (KEY-4)."""


class KeyGuard:
    """Remembers what CPA said about the key, for everything that uses it (KEY-1)."""

    def __init__(self, cpa: Cpa, now: Callable[[], datetime]) -> None:
        self.trouble: Trouble | None = None
        self._cpa: Cpa = cpa
        self._now: Callable[[], datetime] = now
        self._rejected: Secret | None = None
        self._waiting: Trouble | None = None
        self._wait_until: datetime = now()

    def admit(self) -> Secret:
        """Return the key for one group of calls, or raise CallsStoppedError."""
        try:
            key = self._read()
        except ValueError as error:
            raise self._stop(Trouble(code="cpa_key_unusable", reason=str(error))) from None
        if self._rejected is not None and key.reveal() == self._rejected.reveal():
            raise self._stop(REJECTED)
        # A longer time than any wait means that the clock has been set back.
        remaining = self._wait_until - self._now()
        if self._waiting is not None and timedelta() < remaining <= UNAVAILABLE_WAIT:
            raise self._stop(self._waiting)
        # Only now, as a call will be made: until then the rejected key may come back.
        self._rejected = self._waiting = self.trouble = None
        return key

    def check(self, key: Secret, status: int) -> None:
        """Judge the status of CPA's own answer; raise CallsStoppedError if calls must end."""
        match status:
            case 401:
                self._rejected = key
                trouble = REJECTED
            case 403:
                trouble = self._wait(
                    FORBIDDEN_WAIT,
                    "CPA refuses this address: it is blocked, or remote management is off",
                )
            case 404:
                trouble = self._wait(
                    UNAVAILABLE_WAIT, "CPA's management API is not available at this URL"
                )
            case _:
                return
        raise self._stop(trouble)

    def _wait(self, time: timedelta, reason: str) -> Trouble:
        self._wait_until = self._now() + time
        self._waiting = Trouble(code="cpa_unreachable", reason=reason)
        return self._waiting

    def _stop(self, trouble: Trouble) -> CallsStoppedError:
        if trouble != self.trouble:
            logger.warning("no calls to CPA: %s", trouble.reason)
        self.trouble = trouble
        return CallsStoppedError(trouble.reason)

    def _read(self) -> Secret:
        """Return the current key, or raise ValueError without quoting the file (CFG-4)."""
        if self._cpa.key_file is None:
            assert self._cpa.key is not None  # load_settings requires one of them
            return self._cpa.key
        return read_key_file(self._cpa.key_file)


def read_key_file(path: Path) -> Secret:
    # Opening a pipe or device could block for ever.
    if path.exists() and not path.is_file():
        raise ValueError("the key file is not a regular file")
    try:
        return parse_key(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"the key file cannot be read: {error.strerror}") from None
    except UnicodeDecodeError:
        raise ValueError("the key file is not text") from None
    except ValueError as error:
        raise ValueError(f"the key file {error}") from None
