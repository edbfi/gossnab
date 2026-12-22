# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides which client templates from accounts may be published, and what of them (8.5)."""

import re
from typing import override
from unicodedata import normalize
from urllib.parse import unquote
lazy from collections.abc import Collection, Iterable

import msgspec

from gossnab.catalog.client import check_client_catalog
from gossnab.catalog.strict_json import trim
from gossnab.codex.json_types import is_list, is_object, json_type
lazy from gossnab.catalog.client import ClientSnapshot

type Template = dict[str, object]

# Promotional messages. Codex rejects the whole catalog without these fields (CDX-11).
ALWAYS_NULL = ("upgrade", "availability_nux")
# What a template needs besides the above and the fields that CLI-2 requires (CDX-24).
REQUIRED = frozenset(
    {
        "apply_patch_tool_type",
        "tool_mode",
        "use_responses_lite",
        "supports_reasoning_effort_updates",
        # Codex has no default for these and rejects the whole list without them.
        "shell_type",
        "supported_in_api",
        "support_verbosity",
        "experimental_supported_tools",
    }
)
NOT_NULL = ("shell_type", "supported_in_api", "support_verbosity", "experimental_supported_tools")
SHORTEST_IDENTIFIER = 6
# Unicode's Default_Ignorable_Code_Point: characters that are normally invisible.
INVISIBLE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    + r"\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
    + r"\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
MISSING = sentinel("MISSING")


class Identifiers:
    """What must not occur in a template (CDX-16). It never shows its content."""

    def __init__(self, texts: Iterable[str]) -> None:
        folded = {_fold(trim(text)) for text in texts}
        self._folded: frozenset[str] = frozenset(
            text for text in folded if len(text) >= SHORTEST_IDENTIFIER
        )

    @override
    def __repr__(self) -> str:
        return "Identifiers(…)"

    def occur_in(self, value: object) -> bool:
        """Return whether a key or string in this JSON value contains one."""
        pending = [value]
        while pending:  # not recursive, because an answer can be nested very deeply
            item = pending.pop()
            if is_object(item):
                pending += item.keys()
                pending += item.values()
            elif is_list(item):
                pending += item
            elif isinstance(item, str):
                # An address in a link has its "@" written as "%40".
                texts = {_fold(item), _fold(unquote(item))}
                if any(identifier in text for identifier in self._folded for text in texts):
                    return True
        return False


def official_templates(client: ClientSnapshot) -> dict[str, Template]:
    """Return the templates of the accepted client catalog by slug."""
    models = msgspec.json.decode(client.document, type=dict[str, object]).get("models")
    templates = filter(is_object, models if is_list(models) else ())
    return {trim(str(template.get("slug"))): template for template in templates}


def is_acceptable(template: Template) -> bool:
    """Return whether CPA would accept a client catalog with this template (CLI-2)."""
    try:
        check_client_catalog(msgspec.json.encode({"models": [template]}))
    except ValueError, RecursionError:
        return False
    return True


def filter_template(template: Template, official: Collection[Template]) -> Template:
    """Keep what also occurs in an official template with the same JSON type (CDX-11)."""
    kept = _known(template, official)
    return (kept if is_object(kept) else {}) | dict.fromkeys(ALWAYS_NULL)


def is_complete(filtered: Template) -> bool:
    """Return whether everything that CPA and Codex need is left (CDX-24)."""
    messages, truncation = filtered.get("model_messages"), filtered.get("truncation_policy")
    levels = filtered.get("supported_reasoning_levels")
    instructions = messages.get("instructions_template") if is_object(messages) else None
    return (
        filtered.keys() >= REQUIRED
        and all(filtered[name] is not None for name in NOT_NULL)
        and filtered.get("visibility") == "list"
        and is_object(truncation)
        and truncation.keys() >= {"mode", "limit"}
        and is_list(levels)
        and all(is_object(level) and "description" in level for level in levels)
        and isinstance(instructions, str)
        and trim(instructions) != ""
        and is_acceptable(filtered)
    )


def agreed_template(
    templates: Iterable[Template], official: Collection[Template]
) -> Template | None:
    """Return the filtered template, or None if the accounts returned different ones (CDX-12)."""
    # Sorted keys, because their order may differ between accounts (MRG-2).
    different = {
        msgspec.json.encode(filter_template(template, official), order="deterministic")
        for template in templates
    }
    if len(different) != 1:
        return None
    return msgspec.json.decode(different.pop(), type=dict[str, object])


def _known(value: object, official: Collection[object]) -> object:
    """Return what is left of a value, given all official values in the same place."""
    alike = [other for other in official if json_type(other) is json_type(value)]
    if not alike:
        # A field that is null in every official template stays, but without its value.
        return None if official and all(other is None for other in official) else MISSING
    if is_object(value):
        objects = list(filter(is_object, alike))
        members = {
            name: _known(member, [other[name] for other in objects if name in other])
            for name, member in value.items()
        }
        return {name: member for name, member in members.items() if member is not MISSING}
    if is_list(value):
        # Items are compared with those of all official lists in this place.
        items = [item for other in filter(is_list, alike) for item in other]
        known = [_known(item, items) for item in value]
        # What became null has no counterpart either; only a field keeps its place (CDX-11).
        return [
            new
            for item, new in zip(value, known, strict=True)
            if new is not MISSING and (new is not None or item is None)
        ]
    return value


def _fold(text: str) -> str:
    """Remove differences in case, width, composition and invisible characters."""
    return normalize("NFKC", INVISIBLE.sub("", normalize("NFKC", text)).casefold())
