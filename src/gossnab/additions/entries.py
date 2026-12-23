# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds the entry for an added model."""

from datetime import UTC, date, datetime, time
from typing import Literal, cast
lazy from collections.abc import Mapping

import msgspec
from msgspec import Raw, Struct, structs

from gossnab.additions.reasoning import KNOWN_EFFORTS, derive_thinking
from gossnab.catalog.general import Entry
from gossnab.catalog.sections import SECTIONS
from gossnab.catalog.strict_json import trim
lazy from gossnab.catalog.general import NativeCapabilities
lazy from gossnab.sources.models_dev import Record

# The official entries by section and ID.
type Official = Mapping[str, Mapping[str, Entry]]
type Note = Literal["thinking_unknown", "thinking_partial"]


class Addition(Struct, frozen=True, kw_only=True):
    """One generated entry, and where it came from."""

    id: str
    entry: Raw
    origin: Literal["metadata", "manual"]
    # The section whose official entry for this model was used.
    donor: str | None = None
    released: date | None = None
    notes: tuple[Note, ...] = ()


def official_entries(sections: Mapping[str, Raw]) -> dict[str, dict[str, Entry]]:
    """Decode the accepted sections that can get additions."""
    return {
        name: {
            trim(entry.id or ""): entry
            for entry in msgspec.json.decode(sections.get(name, b"null"), type=list[Entry] | None)
            or []
        }
        for name in SECTIONS
    }


def build_addition(
    name: str,
    record: Record,
    official: Official,
    *,
    origin: Literal["metadata", "manual"],
    native_capabilities: NativeCapabilities | None = None,
) -> Addition:
    """Build the entry for this section, with values from a donor before those of the record."""
    section = SECTIONS[name]
    donor_name = next((donor for donor in section.donors if record.id in official[donor]), None)
    donor = Entry() if donor_name is None else official[donor_name][record.id]
    thinking = donor.thinking if section.donor_thinking else None
    notes: tuple[Note, ...] = ()
    if thinking is None:
        thinking = derive_thinking(section, record)
        unfamiliar = bool(record.unknown_options) or not KNOWN_EFFORTS.issuperset(
            record.efforts or ()
        )
        if thinking is None and (record.reasoning is not False or unfamiliar):
            notes = ("thinking_unknown",)
        elif unfamiliar:
            notes = ("thinking_partial",)
    context = _limit(donor.context_length, donor.inputTokenLimit, record.context)
    output = _limit(donor.max_completion_tokens, donor.outputTokenLimit, record.output)
    entry = structs.replace(
        outline(name, record.id, donor.display_name or record.name),
        created=int(datetime.combine(record.release_date, time(), UTC).timestamp()),
        context_length=context,
        # The two can come from different sources.
        max_completion_tokens=min(output, context),
        thinking=thinking,
        native_capabilities=native_capabilities,
        supportedInputModalities=_supported(section.input_modalities, donor, record),
    )
    return Addition(
        id=record.id,
        entry=encode(entry),
        origin=origin,
        donor=donor_name,
        released=record.release_date,
        notes=notes,
    )


def outline(name: str, model: str, display_name: str) -> Entry:
    """Return the fields that follow from the section, the ID and the display name."""
    section = SECTIONS[name]
    return Entry(
        id=model,
        object="model",
        owned_by=section.owned_by,
        type=section.type,
        display_name=display_name,
        name=None if section.name_prefix is None else section.name_prefix + model,
        description=display_name,
        supportedInputModalities=["text"],
        supportedOutputModalities=["text"],
    )


def fields(struct: Struct) -> dict[str, object]:
    """Return the values by field name, in the order of the fields."""
    return {name: cast("object", getattr(struct, name)) for name in struct.__struct_fields__}


def encode(entry: Entry) -> Raw:
    """Encode the entry in the order of its fields, without absent ones."""
    return Raw(msgspec.json.encode(_present(entry)))


def _present(struct: Struct) -> dict[str, object]:
    return {
        name: _present(value) if isinstance(value, Struct) else value
        for name, value in fields(struct).items()
        if value is not None
    }


def _limit(donor: int | None, older_donor: int | None, record: int) -> int:
    """Return the first limit that is set. CPA reads 0 as unset."""
    return next((limit for limit in (donor, older_donor) if limit and limit > 0), record)


def _supported(allowed: tuple[str, ...], donor: Entry, record: Record) -> list[str] | None:
    for given in (donor.supportedInputModalities, record.input_modalities):
        if modalities := [modality for modality in allowed if modality in (given or ())]:
            return modalities
    return None
