# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides which public records may be added to a section."""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
lazy from collections.abc import Collection, Iterable, Mapping

from msgspec import Struct

from gossnab.catalog.strict_json import trim
lazy from gossnab.catalog.sections import Automatic
lazy from gossnab.config.settings import AutomaticSection
lazy from gossnab.sources.models_dev import Record

MOST_ADDITIONS = 10
# CPA reads limits as 64-bit integers.
LARGEST_LIMIT = 2**63 - 1
DAY = timedelta(days=1)
VERSION_SUFFIX = re.compile(r"-([0-9]{8}|latest)\Z")

type Reason = Literal[
    "invalid_record",
    "official",
    "previously_official",
    "history_full",
    "excluded",
    "alias",
    "status",
    "release_date",
    "model_type",
    "modality",
    "id_pattern",
    "not_confirmed",
    "official_empty",
    "limit",
]


class Rejection(Struct, frozen=True, kw_only=True):
    id: str
    reason: Reason
    # None if the record has no readable date.
    released: date | None


class Admission(Struct, frozen=True, kw_only=True):
    """The outcome for one section."""

    # Newest first.
    admitted: tuple[Record, ...]
    # By ID.
    rejected: tuple[Rejection, ...]
    # When the first record that is too far in the future is no longer too far away.
    next_release: datetime | None


def admit(
    rules: Automatic,
    records: Iterable[Record],
    skipped: Mapping[str, date | None],
    *,
    official: Collection[str],
    removed: Collection[str] | None = (),
    settings: AutomaticSection,
    confirmed: Collection[str] | None,
    now: datetime,
) -> Admission:
    """Apply the rules in order; the first one that fails gives the reason.

    `skipped` has the release dates of invalid records by ID, `confirmed` those on Google's Ultra page.
    """
    rejected = [
        Rejection(id=name, reason="invalid_record", released=released)
        for name, released in skipped.items()
    ]

    def reject(record: Record, reason: Reason) -> None:
        rejected.append(Rejection(id=record.id, reason=reason, released=record.release_date))

    withdrawn = {_undated(name) for name in (*rules.previously_official, *(removed or ()))}
    candidates: dict[str, Record] = {}
    for record in records:
        if not is_valid(record):
            reject(record, "invalid_record")
        elif record.id in official:
            reject(record, "official")
        elif not settings.exclude.isdisjoint({record.id, _undated(record.id)}):
            reject(record, "excluded")
        elif removed is None:
            reject(record, "history_full")
        elif _undated(record.id) in withdrawn:
            reject(record, "previously_official")
        else:
            candidates[record.id] = record

    # Later rules do not bring an alias back: it is the same model under another name.
    aliases = _aliases(candidates, official)
    latest = now.astimezone(UTC).date() + DAY
    remaining: list[Record] = []
    upcoming: list[date] = []
    for record in candidates.values():
        if record.id in aliases:
            reject(record, "alias")
        elif record.status not in {None, "beta"}:
            reject(record, "status")
        elif not settings.released_after <= record.release_date <= latest:
            reject(record, "release_date")
            if record.release_date > latest:
                upcoming.append(record.release_date)
        elif record.type not in {None, "chat"}:
            # Some specialized models, including embeddings, also advertise text in and out.
            reject(record, "model_type")
        elif "text" not in record.input_modalities or record.output_modalities != ("text",):
            reject(record, "modality")
        elif not _matches(rules, record.id):
            reject(record, "id_pattern")
        elif rules.ultra and record.id not in (confirmed or ()):
            reject(record, "not_confirmed")
        elif rules.ultra and not official:
            reject(record, "official_empty")
        else:
            remaining.append(record)

    remaining.sort(key=lambda record: (-record.release_date.toordinal(), record.id))
    for record in remaining[MOST_ADDITIONS:]:
        reject(record, "limit")
    return Admission(
        admitted=tuple(remaining[:MOST_ADDITIONS]),
        rejected=tuple(sorted(rejected, key=lambda rejection: rejection.id)),
        next_release=datetime.combine(min(upcoming) - DAY, time(), UTC) if upcoming else None,
    )


def is_valid(record: Record) -> bool:
    """Return whether an entry can be built from the record."""
    return (
        record.id != ""
        and record.id == trim(record.id)
        and trim(record.name) != ""
        and 0 < record.output <= record.context <= LARGEST_LIMIT
    )


def _aliases(candidates: Collection[str], official: Collection[str]) -> set[str]:
    """Return the candidates that are another name for an official or a better candidate."""
    names: dict[str, set[str]] = {}
    for candidate in candidates:
        names.setdefault(_undated(candidate), set()).add(candidate)
    taken = {_undated(name) for name in official}
    aliases: set[str] = set()
    for undated, group in names.items():
        if undated not in taken:
            # Without a plain name the newest date is kept, as "-latest" can change its meaning.
            dated = [name for name in group if not name.endswith("-latest")]
            group.remove(undated if undated in group else max(dated or group))
        aliases |= group
    return aliases


def _undated(name: str) -> str:
    return VERSION_SUFFIX.sub("", name)


def _matches(rules: Automatic, name: str) -> bool:
    words = name.split("-")
    return bool(rules.id_pattern.fullmatch(name)) and rules.excluded_words.isdisjoint(words)
