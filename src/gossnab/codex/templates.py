# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides which client templates from accounts may be published, and what of them (8.5)."""

import re
from typing import Annotated, Literal, override
from unicodedata import normalize
from urllib.parse import unquote
lazy from collections.abc import Collection, Iterable

import msgspec
from msgspec import Meta, Struct

from gossnab.catalog.client import check_client_catalog
from gossnab.catalog.strict_json import trim
from gossnab.codex.json_types import is_list, is_object, json_type
lazy from gossnab.catalog.client import ClientSnapshot

type Template = dict[str, object]

# Promotional messages. Codex rejects the whole catalog without these fields (CDX-11).
ALWAYS_NULL = ("upgrade", "availability_nux")
SHORTEST_IDENTIFIER = 6
# Unicode's Default_Ignorable_Code_Point: characters that are normally invisible.
INVISIBLE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    + r"\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
    + r"\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
MISSING = sentinel("MISSING")


type Int32 = Annotated[int, Meta(ge=-(2**31), le=2**31 - 1)]
type Int64 = Annotated[int, Meta(ge=-(2**63), le=2**63 - 1)]


# Values that Codex does not know are fine here, but not an empty one.
type Effort = Annotated[str, Meta(min_length=1)]


class Level(Struct, frozen=True, kw_only=True):
    effort: Effort
    description: str


class Truncation(Struct, frozen=True, kw_only=True):
    mode: Literal["bytes", "tokens"]
    limit: Int64


class ServiceTier(Struct, frozen=True, kw_only=True):
    id: str
    name: str
    description: str


class Guardian(Struct, frozen=True, kw_only=True):
    async_classifier_mode: Literal["snapshot", "conversation"] | None = None
    reasoning_effort: Effort | None = None


class Messages(Struct, frozen=True, kw_only=True):
    instructions_template: Annotated[str, Meta(pattern=r"\S")]
    guardian_v2: Guardian | None = None


class CodexModel(Struct, frozen=True, kw_only=True):
    """The fields that Codex decodes into fixed types.

    It rejects the whole list if one model lacks a field without a default here, or has a value
    that it does not know. The names and values are those of `ModelInfo` in Codex's source.
    """

    # The promotional messages, see ALWAYS_NULL.
    upgrade: None
    availability_nux: None
    visibility: Literal["list"]
    shell_type: Literal["unified_exec", "default", "local", "shell_command", "disabled"]
    supported_in_api: bool
    priority: Int32
    support_verbosity: bool
    context_window: Int64
    max_context_window: Int64
    truncation_policy: Truncation
    experimental_supported_tools: list[str]
    # Current versions do without it, but not those up to 0.147.
    supports_parallel_tool_calls: bool
    supported_reasoning_levels: list[Level]
    # Codex could do without these, but CPA relies on them.
    apply_patch_tool_type: Literal["freeform"] | None
    tool_mode: str | None
    use_responses_lite: bool
    supports_reasoning_effort_updates: bool
    model_messages: Messages
    default_verbosity: Literal["low", "medium", "high"] | None = None
    default_reasoning_summary: Literal["auto", "concise", "detailed", "none"] = "auto"
    web_search_tool_type: Literal["text", "text_and_image"] = "text"
    input_modalities: list[Literal["text", "image", "audio"]] = []
    additional_speed_tiers: list[str] = []
    service_tiers: list[ServiceTier] = []
    default_service_tier: str | None = None
    skill_catalog_layout: Literal["legacy", "descriptions", "descriptions_and_names"] | None = None
    multi_agent_reasoning_effort: Effort | None = None
    auto_compact_token_limit: Int64 | None = None
    effective_context_window_percent: Int64 = 95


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
    """Return whether CPA and Codex can read what is left (CDX-24)."""
    try:
        _ = msgspec.convert(filtered, CodexModel)
    except msgspec.ValidationError:
        return False
    return is_acceptable(filtered)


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


def _field(value: object, official: Collection[object]) -> object:
    """Return what is left of a field. An object without a member that all official ones have is
    dropped: Codex may require that member, and rejects the whole list without it (CDX-24).
    """
    known = _known(value, official)
    if is_object(known):
        always = set[str].intersection(*(set(other) for other in filter(is_object, official)))
        if not known.keys() >= always:
            return MISSING
    return known


def _known(value: object, official: Collection[object]) -> object:
    """Return what is left of a value, given all official values in the same place."""
    alike = [other for other in official if json_type(other) is json_type(value)]
    if not alike:
        # A field that is null in every official template stays, but without its value.
        return None if official and all(other is None for other in official) else MISSING
    if isinstance(value, int | float) and not _is_plausible(value, alike):
        return MISSING
    if is_object(value):
        objects = list(filter(is_object, alike))
        members = {
            name: _field(member, [other[name] for other in objects if name in other])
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


def _is_plausible(number: float, official: Collection[object]) -> bool:
    """Return whether Codex can read a number where it reads the official ones.

    It decodes most numbers into integer types, some of them unsigned and of 32 bits.
    """
    if not all(isinstance(other, int) and 0 <= other < 2**32 for other in official):
        return True
    return isinstance(number, int) and 0 <= number < 2**32


def _fold(text: str) -> str:
    """Remove differences in case, width, composition and invisible characters."""
    return normalize("NFKC", INVISIBLE.sub("", normalize("NFKC", text)).casefold())
