# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogs as they are served right now (ARC-3)."""

from hashlib import sha256
lazy from datetime import datetime

from msgspec import Struct


class Document(Struct, frozen=True, kw_only=True):
    body: bytes
    etag: str
    changed_at: datetime


class Publication(Struct, frozen=True, kw_only=True):
    """Replaced as a whole, so that a request never sees a half-updated state."""

    general: Document | None = None
    client: Document | None = None


def renew(current: Document | None, body: bytes | None, now: datetime) -> Document | None:
    """Return a document with this body; the current one if nothing changed or nothing is new."""
    if body is None or (current is not None and current.body == body):
        return current
    return Document(body=body, etag=f'"{sha256(body).hexdigest()}"', changed_at=now)
