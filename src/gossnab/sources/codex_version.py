# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns npm's record of the Codex client into its latest version (CDX-13)."""

from typing import Annotated, Never

import msgspec
from msgspec import Meta, Struct


class CodexVersion(Struct, frozen=True, kw_only=True):
    # A preview is not what users run (CDX-14).
    version: Annotated[str, Meta(pattern=r"^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}\Z")]

    @property
    def validator(self) -> None:
        """The registry sends none that Gossnab uses."""
        return None

    @property
    def holds(self) -> dict[str, Never]:
        """Nothing: there is only one value."""
        return {}


def read_codex_version(body: bytes) -> CodexVersion:
    """Return the version; raise ValueError if there is none or it is not a plain one."""
    try:
        return msgspec.json.decode(body, type=CodexVersion)
    except RecursionError:
        raise ValueError("nested too deeply") from None
