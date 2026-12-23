# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accepts general catalog sections and tracks withdrawals from the primary."""

from datetime import datetime, timedelta
from typing import Annotated
lazy from collections.abc import Collection, Mapping

from msgspec import Meta, Raw, Struct, structs

from gossnab.catalog.general import assemble, check_sections, section_ids
from gossnab.catalog.sections import AUTOMATIC, CONSUMED, DECODED, SAFE_WHEN_EMPTY
from gossnab.catalog.strict_json import MAX_BYTES

PATIENCE = timedelta(hours=24)
# A smaller section may lose any number of entries but its last.
SHRINK_MINIMUM = 8
# A reason can quote an ID, which upstream could make very long.
LONGEST_REASON = 200
# Bound persistent history even if a source continually changes IDs.
MAX_REMOVED_CHARS = 256 * 1024


class Hold(Struct, frozen=True, kw_only=True):
    """Why a section keeps its previous content, and since when."""

    reason: str
    since: Annotated[datetime, Meta(tz=True)]
    # An invalid section is never accepted, however long it lasts.
    invalid: bool


class GeneralSnapshot(Struct, frozen=True, kw_only=True):
    """Everything kept from the accepted general catalog, stored as one file."""

    sections: Mapping[str, Raw]
    holds: Mapping[str, Hold]
    etag: str | None
    # Only IDs missing from their own section. Older snapshots start with no history.
    # None pauses automatic additions for a section whose history no longer fits.
    removed: Mapping[str, frozenset[str] | None] = {}
    # While serving a mirror, compare the next primary to the last accepted primary.
    # This keeps one set of IDs per section, regardless of churn on the mirror.
    before_mirror: Mapping[str, frozenset[str]] = {}

    @property
    def validator(self) -> str | None:
        """The ETag to send. A 304 during a hold could hide a recovery."""
        return None if self.holds else self.etag


class Rejection(Struct, frozen=True, kw_only=True):
    """Why a first document was not accepted."""

    reason: str
    invalid: bool


def accept(
    previous: GeneralSnapshot | None,
    sections: Mapping[str, Raw],
    *,
    etag: str | None,
    now: datetime,
    empty_since: datetime | None,
    mirror: bool = False,
) -> GeneralSnapshot | Rejection:
    """Judge a newly fetched document. Only one without a predecessor can be rejected.

    `empty_since` is when it began to be rejected only for empty sections, if it has.
    """
    if previous is None:
        may_be_empty = empty_since is not None and now - empty_since >= PATIENCE
        if problem := _first_problem(sections, may_be_empty=may_be_empty):
            return problem
        baseline = {name: frozenset[str]() for name in AUTOMATIC} if mirror else {}
        return GeneralSnapshot(sections=sections, holds={}, etag=etag, before_mirror=baseline)

    holds: dict[str, Hold] = {}
    ending: set[str] = set()
    removed = dict(previous.removed)
    baseline = dict(previous.before_mirror)
    for name in sorted(DECODED):
        before = section_ids(previous.sections.get(name))
        try:
            ids = section_ids(sections.get(name))
        except ValueError as error:
            ids = None
            reason = f"invalid: {error}"[:LONGEST_REASON]
        else:
            reason = _loss(name, before, ids)
        if reason is not None:
            hold = previous.holds.get(name)
            # Time spent invalid does not count towards accepting a loss.
            since = now if hold is None or (hold.invalid and ids is not None) else hold.since
            holds[name] = Hold(reason=reason, since=since, invalid=ids is None)
            if ids is None or now - since < PATIENCE:
                continue
            ending.add(name)
        if name in AUTOMATIC and ids is not None:
            if mirror:
                _ = baseline.setdefault(name, before)
            else:
                _remember(removed, name, baseline.pop(name, before), ids)

    lasting = {name: hold for name, hold in holds.items() if name not in ending}
    merged = _merge(previous.sections, sections, lasting)
    if len(assemble(merged)) > MAX_BYTES:
        # Nothing is replaced, so the holds that were about to end stay too.
        return structs.replace(previous, holds=holds)
    return GeneralSnapshot(
        sections=merged, holds=lasting, etag=etag, removed=removed, before_mirror=baseline
    )


def _remember(
    removed: dict[str, frozenset[str] | None],
    name: str,
    before: frozenset[str],
    ids: frozenset[str],
) -> None:
    history = removed.get(name, frozenset())
    if history is None:
        return
    missing = (history | before) - ids
    if missing:
        removed[name] = missing if sum(map(len, missing)) <= MAX_REMOVED_CHARS else None
    else:
        _ = removed.pop(name, None)


def _merge(old: Mapping[str, Raw], new: Mapping[str, Raw], held: Collection[str]) -> dict[str, Raw]:
    """Take held sections from the old document and the rest, with its order, from the new one."""
    kept = {name: section for name, section in old.items() if name in held}
    # A held section may have no old copy, when it arrived invalid.
    return {name: raw for name, raw in {**new, **kept}.items() if name not in held or name in kept}


def _first_problem(sections: Mapping[str, Raw], *, may_be_empty: bool) -> Rejection | None:
    """Judge a document as a whole, as there is nothing to compare it with."""
    try:
        check_sections(sections)
    except ValueError as error:
        return Rejection(reason=str(error)[:LONGEST_REASON], invalid=True)
    required = sorted(CONSUMED - SAFE_WHEN_EMPTY)
    empty = [name for name in required if not section_ids(sections.get(name))]
    if empty and not may_be_empty:
        return Rejection(reason=f"missing or empty: {', '.join(empty)}", invalid=False)
    return None


def _loss(name: str, old: frozenset[str], new: frozenset[str]) -> str | None:
    """Return what a valid section lost, if that is enough to hold it."""
    if name not in CONSUMED:
        return None
    if old and not new:
        return "missing or empty"
    lost = len(old - new)
    if len(old) >= SHRINK_MINIMUM and lost * 2 > len(old):
        return f"lost {lost} of {len(old)} entries"
    return None
