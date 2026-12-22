# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns Google's page about AI Ultra in other apps into the model IDs it confirms (6.5)."""

import re
from datetime import datetime, timedelta
from typing import Annotated
lazy from collections.abc import Collection

from msgspec import Meta, Struct

from gossnab.catalog.sections import GOOGLE_ID

VALIDITY = timedelta(days=7)
# Used line by line, so that a stray backtick cannot pair up with one in a later line.
CODE_SPAN = re.compile(r"(?<!`)(`++)([^`]+)\1(?!`)")


class UltraSnapshot(Struct, frozen=True, kw_only=True):
    """The confirmed IDs, sorted, and when the page last confirmed them.

    Only the IDs are stored (STO-4). After a restart the 7 days start again (ULT-3), so the
    stored IDs are loaded with the current time as `checked_at`.
    """

    ids: tuple[str, ...]
    checked_at: Annotated[datetime, Meta(tz=True)]

    @property
    def validator(self) -> None:
        """The page has no ETag (SRC-3)."""
        return None

    @property
    def expires_at(self) -> datetime:
        """When the list stops confirming, which is a build deadline (ULT-3, ARC-2)."""
        return self.checked_at + VALIDITY

    def confirms(self, model_id: str, now: datetime) -> bool:
        """Say whether Google's list still allows this model."""
        return now < self.expires_at and model_id in self.ids


def read_ultra_page(body: bytes, *, official: Collection[str], now: datetime) -> UltraSnapshot:
    """Return what the page confirms, or raise ValueError if it is not the page we know (ULT-2).

    `official` holds the current official IDs of `google-ultra`.
    """
    ids = {
        span[2]
        for line in body.decode("utf-8").splitlines()
        for span in CODE_SPAN.finditer(line)
        if GOOGLE_ID.fullmatch(span[2])
    }
    if ids.isdisjoint(official):
        raise ValueError("the page names no official google-ultra model")
    return UltraSnapshot(ids=tuple(sorted(ids)), checked_at=now)
