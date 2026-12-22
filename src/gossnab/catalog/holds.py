# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides which sections of a new general catalog replace the accepted ones (6.2)."""

from datetime import datetime, timedelta
from typing import Annotated
lazy from collections.abc import Collection, Mapping

from msgspec import Meta, Raw, Struct, structs

from gossnab.catalog.general import assemble, check_sections, section_ids
from gossnab.catalog.sections import CONSUMED, DECODED, SAFE_WHEN_EMPTY
from gossnab.catalog.strict_json import MAX_BYTES

PATIENCE = timedelta(hours=24)
# A smaller section may lose any number of entries but its last (OFF-3).
SHRINK_MINIMUM = 8
# A reason can quote an ID, which upstream could make very long.
LONGEST_REASON = 200


class Hold(Struct, frozen=True, kw_only=True):
    """Why a section keeps its previous content, and since when."""

    reason: str
    since: Annotated[datetime, Meta(tz=True)]
    # An invalid section is never accepted, however long it lasts (OFF-7).
    invalid: bool


class GeneralSnapshot(Struct, frozen=True, kw_only=True):
    """Everything kept from the accepted general catalog, stored as one file (OFF-8)."""

    sections: Mapping[str, Raw]
    holds: Mapping[str, Hold]
    etag: str | None

    @property
    def validator(self) -> str | None:
        """The ETag to send. A 304 during a hold could hide a recovery (OFF-6)."""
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
) -> GeneralSnapshot | Rejection:
    """Judge a newly fetched document. Only one without a predecessor can be rejected.

    `empty_since` is when it began to be rejected only for empty sections, if it has (OFF-4).
    """
    if previous is None:
        may_be_empty = empty_since is not None and now - empty_since >= PATIENCE
        if problem := _first_problem(sections, may_be_empty=may_be_empty):
            return problem
        return GeneralSnapshot(sections=sections, holds={}, etag=etag)

    holds: dict[str, Hold] = {}
    ending: set[str] = set()
    for name in sorted(DECODED):
        try:
            ids = section_ids(sections.get(name))
        except ValueError as error:
            reason, invalid = f"invalid: {error}"[:LONGEST_REASON], True
        else:
            reason, invalid = _loss(name, section_ids(previous.sections.get(name)), ids), False
        if reason is None:
            continue
        hold = previous.holds.get(name)
        # Time spent invalid does not count towards accepting a loss.
        since = now if hold is None or (hold.invalid and not invalid) else hold.since
        holds[name] = Hold(reason=reason, since=since, invalid=invalid)
        if not invalid and now - since >= PATIENCE:
            ending.add(name)

    lasting = {name: hold for name, hold in holds.items() if name not in ending}
    merged = _merge(previous.sections, sections, lasting)
    if len(assemble(merged)) > MAX_BYTES:
        # Nothing is replaced, so the holds that were about to end stay too (OFF-8).
        return structs.replace(previous, holds=holds)
    return GeneralSnapshot(sections=merged, holds=lasting, etag=etag)


def _merge(old: Mapping[str, Raw], new: Mapping[str, Raw], held: Collection[str]) -> dict[str, Raw]:
    """Take held sections from the old document and the rest, with its order, from the new one."""
    kept = {name: section for name, section in old.items() if name in held}
    # A held section may have no old copy, when it arrived invalid.
    return {name: raw for name, raw in {**new, **kept}.items() if name not in held or name in kept}


def _first_problem(sections: Mapping[str, Raw], *, may_be_empty: bool) -> Rejection | None:
    """Judge a document as a whole, as there is nothing to compare it with (OFF-4)."""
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
    """Return what a valid section lost, if that is enough to hold it (OFF-3)."""
    if name not in CONSUMED:
        return None
    if old and not new:
        return "missing or empty"
    lost = len(old - new)
    if len(old) >= SHRINK_MINIMUM and lost * 2 > len(old):
        return f"lost {lost} of {len(old)} entries"
    return None
