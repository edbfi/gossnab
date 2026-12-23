# SPDX-License-Identifier: AGPL-3.0-or-later
"""Selects the additions of every section, and explains what was left out (7)."""

from datetime import date, datetime
lazy from collections.abc import Collection, Iterable, Mapping

from msgspec import Raw, Struct

from gossnab.additions.admission import Rejection, admit
from gossnab.additions.entries import Addition, build_addition, official_entries
from gossnab.additions.manual import ManualProblem, build_manual
from gossnab.catalog.sections import SECTIONS
lazy from gossnab.config.settings import AutomaticSection, ManualModel
lazy from gossnab.sources.models_dev import Record


class UnusedManual(Struct, frozen=True, kw_only=True):
    """A manual model that is superseded or failing."""

    section: str
    id: str
    reason: ManualProblem


class Selection(Struct, frozen=True, kw_only=True):
    # By section, in the order in which they follow the official entries.
    additions: Mapping[str, tuple[Addition, ...]]
    rejections: Mapping[str, tuple[Rejection, ...]]
    unused_manual: tuple[UnusedManual, ...]
    # When a release date in the future changes the result without new input.
    next_release: datetime | None


def select_additions(
    official: Mapping[str, Raw],
    records: Mapping[str, Mapping[str, Record]],
    skipped: Mapping[str, Mapping[str, date | None]],
    *,
    sections: Mapping[str, AutomaticSection],
    models: Iterable[ManualModel],
    confirmed: Collection[str] | None,
    now: datetime,
    removed: Mapping[str, frozenset[str] | None] | None = None,
) -> Selection:
    """Select from accepted sections, and from records by provider and ID.

    `skipped` has each provider's invalid records, by ID with their release date. `confirmed` has the IDs on
    Google's Ultra page, or is None without a usable list.
    """
    entries = official_entries(official)
    additions: dict[str, dict[str, Addition]] = {name: {} for name in SECTIONS}
    rejections: dict[str, tuple[Rejection, ...]] = {}
    releases: list[datetime] = []
    for name, section in SECTIONS.items():
        rules = section.automatic
        if rules is None or not sections[name].enabled:
            continue
        admission = admit(
            rules,
            records.get(rules.provider, {}).values(),
            skipped.get(rules.provider, {}),
            official=entries[name].keys(),
            removed=removed.get(name, ()) if removed is not None else (),
            settings=sections[name],
            confirmed=confirmed,
            now=now,
        )
        rejections[name] = admission.rejected
        if admission.next_release is not None:
            releases.append(admission.next_release)
        for record in admission.admitted:
            additions[name][record.id] = build_addition(name, record, entries, origin="metadata")

    unused: list[UnusedManual] = []
    for model in models:
        result = build_manual(model, entries, records, skipped)
        if isinstance(result, Addition):
            additions[model.section][model.id] = result
        else:
            unused.append(UnusedManual(section=model.section, id=model.id, reason=result))
    return Selection(
        additions={
            name: tuple(sorted(added.values(), key=_position)) for name, added in additions.items()
        },
        rejections=rejections,
        unused_manual=tuple(unused),
        next_release=min(releases, default=None),
    )


def _position(addition: Addition) -> tuple[date, str]:
    return addition.released or date.max, addition.id
