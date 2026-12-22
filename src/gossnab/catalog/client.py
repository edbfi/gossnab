# SPDX-License-Identifier: AGPL-3.0-or-later
"""The client catalog: what is kept of it and CPA's rules for it (CLI-1, CLI-2)."""

import math
from typing import Annotated, Never

import msgspec
from msgspec import UNSET, Meta, Raw, Struct, UnsetType

from gossnab.catalog.strict_json import check_spelling, decode, trim

type Text = Annotated[str, Meta(pattern=r"\S")]
# CPA decodes these as floats, so 272000.0 is an integer to it.
type Count = Annotated[float, Meta(ge=0, lt=2.0**63, multiple_of=1)]
type PositiveCount = Annotated[float, Meta(gt=0, lt=2.0**63, multiple_of=1)]


class Level(Struct, frozen=True, kw_only=True):
    effort: Text


class Template(Struct, frozen=True, kw_only=True):
    """The fields CPA requires. Other fields are not checked."""

    slug: Text
    display_name: Text
    description: Text
    base_instructions: Text
    minimal_client_version: Text
    visibility: Text
    default_reasoning_level: Text
    context_window: PositiveCount
    max_context_window: PositiveCount
    priority: Count
    supported_reasoning_levels: Annotated[list[Level], Meta(min_length=1)]
    supports_reasoning_effort_updates: bool | UnsetType = UNSET


class Catalog(Struct, frozen=True, kw_only=True):
    models: Annotated[list[Template], Meta(min_length=1)]


class ClientSnapshot(Struct, frozen=True, kw_only=True):
    """The accepted client catalog, with its exact bytes."""

    document: Raw
    etag: str | None

    @property
    def validator(self) -> str | None:
        """The ETag to send."""
        return self.etag

    @property
    def holds(self) -> dict[str, Never]:
        """Nothing: the document is accepted or rejected as a whole (CLI-1)."""
        return {}


def check_client_catalog(data: bytes) -> None:
    """Raise ValueError with the reason if CPA would reject this document."""
    document = decode(data, number=_number)
    catalog = msgspec.convert(document, Catalog)
    check_spelling(msgspec.convert(document, dict[str, object]), Catalog.__struct_fields__)
    slugs: set[str] = set()
    for template in catalog.models:
        slug = trim(template.slug)
        if slug in slugs:
            raise ValueError(f"duplicate slug {slug!r}")
        slugs.add(slug)
        try:
            _check_template(template)
        except ValueError as error:
            raise ValueError(f"{slug!r}: {error}") from None


def _number(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("a number is out of range")
    return number


def _check_template(template: Template) -> None:
    if template.context_window > template.max_context_window:
        raise ValueError("context_window exceeds max_context_window")
    efforts = [trim(level.effort) for level in template.supported_reasoning_levels]
    if len(set(efforts)) != len(efforts):
        raise ValueError("duplicate reasoning effort")
    if trim(template.default_reasoning_level) not in efforts:
        raise ValueError("default_reasoning_level is not a supported level")
