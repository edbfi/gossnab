# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decodes official documents, refusing what CPA's decoder refuses or reads differently (SRC-7)."""

import json
import re
from itertools import accumulate
from typing import cast
lazy from collections.abc import Callable, Iterable

import msgspec

# CPA's limits for one document (3.1).
MAX_BYTES = 8 * 1024 * 1024
MAX_DEPTH = 10_000
# What Go's strings.TrimSpace removes.
SPACE = "\t\n\v\f\r \x85\xa0\u1680\u2028\u2029\u202f\u205f\u3000" + "".join(
    map(chr, range(0x2000, 0x200B))
)
# Everything but brackets outside strings. Possessive, so long strings need no backtracking.
NOT_BRACKETS = re.compile(r'"[^"\\]*+(?:\\.[^"\\]*+)*+"|[^][{}"]++')


def decode(data: bytes, *, number: Callable[[str], object]) -> object:
    """Return the document, with `number` applied to each number's text, or raise ValueError."""
    if len(data) > MAX_BYTES:
        raise ValueError("larger than 8 MiB")
    text = data.decode("utf-8")
    try:
        # Unlike json, msgspec refuses NaN, Infinity and half a pair of escaped surrogates.
        _ = msgspec.json.decode(data, type=msgspec.Raw)
        document = cast(
            "object",
            json.loads(
                text,
                object_pairs_hook=_object,
                parse_int=number,
                parse_float=number,
            ),
        )
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if _depth(text) > MAX_DEPTH:
        raise ValueError("nested too deeply")
    return document


def trim(text: str) -> str:
    """Trim like CPA. Python's own strip() also removes four control characters."""
    return text.strip(SPACE)


def check_spelling(keys: Iterable[str], known: Iterable[str]) -> None:
    """Refuse a key that CPA, which ignores case in field names, would read as a known one."""
    names = {name.casefold(): name for name in known}
    for key in keys:
        name = names.get(key.casefold(), key)
        if name != key:
            raise ValueError(f"CPA would read {key!r} as {name!r}")


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    members = dict(pairs)
    if len(members) != len(pairs):
        raise ValueError("an object has a duplicate key")
    return members


def _depth(text: str) -> int:
    brackets = NOT_BRACKETS.sub("", text)
    return max(accumulate(1 if bracket in "[{" else -1 for bracket in brackets), default=0)
