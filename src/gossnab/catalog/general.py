# SPDX-License-Identifier: AGPL-3.0-or-later
"""The general catalog: its sections and CPA's rules for them (3.2)."""

from typing import Annotated
lazy from collections.abc import Mapping

import msgspec
from msgspec import Meta, Raw, Struct

from gossnab.catalog.sections import DECODED
from gossnab.catalog.strict_json import check_spelling, decode, trim

# CPA's decoder takes null for any typed field and leaves the field at its zero value.
type Text = str | None
type Integer = Annotated[int, Meta(ge=-(2**63), le=2**63 - 1)] | None
type Boolean = bool | None
type Texts = list[str] | None


class Thinking(Struct, frozen=True, kw_only=True):
    min: Integer = None
    max: Integer = None
    zero_allowed: Boolean = None
    dynamic_allowed: Boolean = None
    disable_type: Text = None
    levels: Texts = None
    modes: Texts = None


class NativeCapabilities(Struct, frozen=True, kw_only=True):
    web_search: Boolean = None
    tool_search: Boolean = None


class Config(Struct, frozen=True, kw_only=True):
    override_header: dict[str, str | None] | None = None


class Entry(Struct, frozen=True, kw_only=True):
    """The fields CPA decodes into fixed types. Other fields are not checked."""

    id: Text = None
    object: Text = None
    owned_by: Text = None
    type: Text = None
    display_name: Text = None
    name: Text = None
    version: Text = None
    description: Text = None
    created: Integer = None
    inputTokenLimit: Integer = None
    outputTokenLimit: Integer = None
    context_length: Integer = None
    max_completion_tokens: Integer = None
    supports_web_search: Boolean = None
    supports_decisions: Boolean = None
    supportedGenerationMethods: Texts = None
    supported_parameters: Texts = None
    supportedInputModalities: Texts = None
    supportedOutputModalities: Texts = None
    thinking: Thinking | None = None
    native_capabilities: NativeCapabilities | None = None
    config: Config | None = None


NESTED = {"thinking": Thinking, "native_capabilities": NativeCapabilities, "config": Config}


def split(data: bytes) -> dict[str, Raw]:
    """Return every section's exact bytes in document order, or raise ValueError (SRC-7, OFF-1)."""
    _ = decode(data, number=str)
    sections = msgspec.json.decode(data, type=dict[str, Raw])
    check_spelling(sections, DECODED)
    return sections


def assemble(sections: Mapping[str, Raw]) -> bytes:
    """Return the document with these sections, in this order and with their exact bytes."""
    return msgspec.json.encode(sections)


def section_ids(section: Raw | None) -> frozenset[str]:
    """Return the trimmed IDs of a section CPA accepts, or raise ValueError with the reason."""
    if section is None:
        return frozenset()
    entries = msgspec.json.decode(section, type=list[Entry | None] | None) or []
    ids: set[str] = set()
    for index, entry in enumerate(entries):
        if entry is None:
            raise ValueError(f"entry {index} is null")
        trimmed = trim(entry.id or "")
        if not trimmed:
            raise ValueError(f"entry {index} has an empty ID")
        if trimmed in ids:
            raise ValueError(f"duplicate ID {trimmed!r}")
        ids.add(trimmed)
    for fields in msgspec.json.decode(section, type=list[dict[str, Raw]] | None) or []:
        check_spelling(fields, Entry.__struct_fields__)
        for name, shape in NESTED.items():
            members = msgspec.json.decode(fields.get(name, b"null"), type=dict[str, Raw] | None)
            check_spelling(members or {}, shape.__struct_fields__)
    return frozenset(ids)


def check_sections(sections: Mapping[str, Raw]) -> None:
    """Raise ValueError if CPA would reject a document with these sections."""
    for name in sorted(DECODED):
        try:
            _ = section_ids(sections.get(name))
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from None
