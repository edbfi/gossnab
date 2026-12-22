# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chooses the client version that Gossnab states to the Codex service (8.6)."""

import re

from gossnab.codex.templates import official_templates
lazy from gossnab.catalog.client import ClientSnapshot

# The value goes into a URL and headers. The length limit keeps the numbers readable by int().
VERSION = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}")


def choose_version(configured: str, npm: str | None, client: ClientSnapshot) -> str | None:
    """Return the setting, the latest version on npm or the highest that a template needs (CDX-13).

    Only plain versions count (CDX-14). None means that there is not even one of those.
    """
    if configured != "auto":
        return configured
    if npm is not None and VERSION.fullmatch(npm):
        return npm
    templates = official_templates(client).values()
    needed = [str(template.get("minimal_client_version")) for template in templates]
    return max(filter(VERSION.fullmatch, needed), key=_numbers, default=None)


def _numbers(version: str) -> list[int]:
    return [int(number) for number in version.split(".")]
