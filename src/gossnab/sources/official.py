# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns downloads of the two official documents into snapshots."""

lazy from datetime import datetime

from msgspec import Raw

from gossnab.catalog.client import ClientSnapshot, check_client_catalog
from gossnab.catalog.general import split
from gossnab.catalog.holds import GeneralSnapshot, Rejection, accept


class GeneralReader:
    """Remembers since when a first document has only been rejected for empty sections (OFF-4)."""

    def __init__(self) -> None:
        self._empty_since: datetime | None = None

    def __call__(
        self, previous: GeneralSnapshot | None, body: bytes, etag: str | None, now: datetime
    ) -> GeneralSnapshot:
        """Return the new snapshot, or raise ValueError with the reason for a rejection."""
        result = accept(previous, split(body), etag=etag, now=now, empty_since=self._empty_since)
        if isinstance(result, Rejection):
            self._empty_since = None if result.invalid else self._empty_since or now
            raise ValueError(result.reason)
        return result


def read_client(
    _previous: ClientSnapshot | None, body: bytes, etag: str | None, _now: datetime
) -> ClientSnapshot:
    """Return the new snapshot, or raise ValueError with the reason for a rejection (CLI-1)."""
    check_client_catalog(body)
    return ClientSnapshot(document=Raw(body), etag=etag)
