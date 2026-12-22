# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides what can be a management key (CFG-4)."""

from gossnab.config.settings import Secret


def parse_key(text: str) -> Secret:
    """Return the key, or raise ValueError with a reason that does not quote it."""
    key = text.removesuffix("\n").removesuffix("\r")
    if not key.strip() or not key.isprintable():
        raise ValueError("must be a single non-empty line of printable characters")
    return Secret(key)
