# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns Google's page about AI Ultra in other apps into the model IDs it confirms (6.5)."""

import re
from datetime import timedelta
from typing import Never
lazy from collections.abc import Collection, Iterator

from msgspec import Struct

from gossnab.catalog.sections import GOOGLE_ID

# How long a list confirms after its last successful check (ULT-3).
VALIDITY = timedelta(days=7)
# A fence can stand after indentation, quotes and list markers.
FENCE = re.compile(r"(?:[\s>*+-]|[0-9]+[.)]\s)*(`{3,}|~{3,})([^`]*)")
# Used line by line, so that a stray backtick cannot pair up with one in a later line.
CODE_SPAN = re.compile(r"(?<!`)(`++)(.+?)(?<!`)\1(?!`)")


class UltraSnapshot(Struct, frozen=True, kw_only=True):
    """The confirmed IDs, sorted."""

    ids: tuple[str, ...]

    @property
    def validator(self) -> None:
        """The page has no ETag (SRC-3)."""
        return None

    @property
    def holds(self) -> dict[str, Never]:
        """Nothing: the page is accepted or rejected as a whole (ULT-2)."""
        return {}


def read_ultra_page(body: bytes, official: Collection[str]) -> UltraSnapshot:
    """Return what the page confirms, or raise ValueError if it is not the page we know (ULT-2).

    `official` holds the current official IDs of `google-ultra`.
    """
    ids = {
        span[2]
        for line in _outside_fences(body.decode("utf-8"))
        for span in CODE_SPAN.finditer(line)
        if GOOGLE_ID.fullmatch(span[2])
    }
    # Without any official model there is nothing to know the page by, and nothing is added (ADM-9).
    if not ids or (official and ids.isdisjoint(official)):
        raise ValueError("the page names no official google-ultra model")
    return UltraSnapshot(ids=tuple(sorted(ids)))


def _outside_fences(text: str) -> Iterator[str]:
    """Yield the lines that are not part of a fenced block, which may hold examples."""
    fence = ""
    for line in text.splitlines():
        match = FENCE.fullmatch(line)
        if not fence:
            if match:
                fence = match[1]
            else:
                yield line
        elif match and match[1].startswith(fence) and not match[2].strip():
            fence = ""
