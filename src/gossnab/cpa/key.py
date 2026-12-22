# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides whether CPA may be called, and with which key (9.1)."""

import logging
import os
import stat
from typing import Literal
lazy from collections.abc import Callable
lazy from pathlib import Path

from msgspec import Struct

from gossnab.config.keys import parse_key
lazy from gossnab.config.settings import Cpa, Secret

# CPA blocks an address for 30 minutes after 5 failed logins (KEY-2).
FORBIDDEN_WAIT = 35 * 60.0
UNAVAILABLE_WAIT = 3600.0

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

    def __init__(self, cpa: Cpa, monotonic: Callable[[], float]) -> None:
        self.trouble: Trouble | None = None
        self._cpa: Cpa = cpa
        self._monotonic: Callable[[], float] = monotonic
        self._rejected: Secret | None = None
        self._waiting: Trouble | None = None
        self._wait_until: float = monotonic()

    def admit(self) -> Secret:
        """Return the key for one group of calls, or raise CallsStoppedError."""
        try:
            key = self._read()
        except ValueError as error:
            raise self._stop(Trouble(code="cpa_key_unusable", reason=str(error))) from None
        if self._rejected is not None and key.reveal() == self._rejected.reveal():
            raise self._stop(REJECTED)
        if self._waiting is not None and self._monotonic() < self._wait_until:
            raise self._stop(self._waiting)
        self._waiting = self.trouble = None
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
                # Only when CPA has accepted another key: a slower call may still succeed with the
                # rejected one, and until then that one may come back.
                if self._rejected is not None and key.reveal() != self._rejected.reveal():
                    self._rejected = None
                return
        raise self._stop(trouble)

    def _wait(self, seconds: float, reason: str) -> Trouble:
        self._wait_until = self._monotonic() + seconds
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
    try:
        # Opening a pipe would otherwise wait for someone to write to it.
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            # Checked first, because open() refuses a directory and leaves the descriptor open.
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise ValueError("is not a regular file")
            with open(descriptor, encoding="utf-8", closefd=False) as file:
                return parse_key(file.read())
        finally:
            os.close(descriptor)
    except OSError as error:
        raise ValueError(f"the key file cannot be read: {error.strerror}") from None
    except UnicodeDecodeError:
        raise ValueError("the key file is not text") from None
    except ValueError as error:
        raise ValueError(f"the key file {error}") from None
