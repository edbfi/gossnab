# SPDX-License-Identifier: AGPL-3.0-or-later
"""Explains which models were added and why others were not (10.2)."""

from typing import Literal
lazy from collections.abc import Mapping
lazy from datetime import date

from msgspec import Struct

lazy from gossnab.additions.entries import Addition
lazy from gossnab.additions.selection import Selection
lazy from gossnab.codex.selection import CodexSelection
lazy from gossnab.config.settings import AutomaticSection


class Faulty(Struct, frozen=True, kw_only=True):
    """An addition whose entry CPA would reject (MRG-4)."""

    section: str
    addition: Addition
    reason: str


class Report(Struct, frozen=True, kw_only=True):
    # None without an official general catalog, or if the build failed with additions.
    selection: Selection | None
    faulty: tuple[Faulty, ...]
    codex: CodexSelection


class Added(Struct, frozen=True, kw_only=True):
    section: str
    id: str
    origin: Literal["metadata", "manual", "codex"]
    donor: str | None = None
    released: date | None = None
    notes: tuple[str, ...] = ()


class LeftOut(Struct, frozen=True, kw_only=True):
    """A model that is not added. Manual ones are always listed."""

    section: str
    # None if even the name could tell something about an account (CDX-16).
    id: str | None
    origin: Literal["metadata", "manual", "codex"]
    reason: str
    released: date | None = None


def added(report: Report) -> list[Added]:
    if report.selection is None:
        return []
    faulty = {(fault.section, fault.addition.id) for fault in report.faulty}
    return [
        *(
            Added(
                section=name,
                id=addition.id,
                origin=addition.origin,
                donor=addition.donor,
                released=addition.released,
                notes=addition.notes,
            )
            for name, additions in report.selection.additions.items()
            for addition in additions
            if (name, addition.id) not in faulty
        ),
        *(
            Added(section=name, id=addition.id, origin="codex")
            for name, additions in report.codex.additions.items()
            for addition in additions
        ),
    ]


def left_out(report: Report, sections: Mapping[str, AutomaticSection]) -> list[LeftOut]:
    """List manual models, and candidates that are recent or have no readable date."""
    if report.selection is None:
        return []
    # A manual model can be there although the rules reject it.
    published = {(line.section, line.id) for line in added(report)}
    return [
        *(
            LeftOut(section=unused.section, id=unused.id, origin="manual", reason=unused.reason)
            for unused in report.selection.unused_manual
        ),
        *(
            LeftOut(
                section=fault.section,
                id=fault.addition.id,
                origin=fault.addition.origin,
                reason=f"faulty: {fault.reason}",
            )
            for fault in report.faulty
        ),
        *(
            LeftOut(
                section=name,
                id=rejection.id,
                origin="metadata",
                reason=rejection.reason,
                released=rejection.released,
            )
            for name, rejections in report.selection.rejections.items()
            for rejection in rejections
            if (name, rejection.id) not in published
            and (rejection.released is None or rejection.released >= sections[name].released_after)
        ),
        *(
            LeftOut(
                section=rejected.section, id=rejected.id, origin="codex", reason=rejected.reason
            )
            for rejected in report.codex.rejections
        ),
        *(
            LeftOut(section="codex", id=withheld.id, origin="codex", reason=withheld.reason)
            for withheld in report.codex.withheld
        ),
    ]
