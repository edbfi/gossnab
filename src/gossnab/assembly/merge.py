# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appends additions to the official sections without touching official bytes (7.6)."""

lazy from collections.abc import Iterable, Mapping

from msgspec import Raw


def append(sections: Mapping[str, Raw], additions: Mapping[str, Iterable[Raw]]) -> dict[str, Raw]:
    """Return the sections in their order, each followed by its additions (MRG-1)."""
    merged = dict(sections)
    for name, entries in additions.items():
        if added := b",".join(bytes(entry) for entry in entries):
            merged[name] = _extend(sections.get(name), added)
    return merged


def _extend(section: Raw | None, added: bytes) -> Raw:
    text = b"" if section is None else bytes(section).strip()
    if text in {b"", b"null"}:
        return Raw(b"[" + added + b"]")
    # Accepted sections are lists, so the last byte closes this one.
    official = text[:-1].rstrip()
    separator = b"" if official == b"[" else b","
    return Raw(official + separator + added + b"]")
