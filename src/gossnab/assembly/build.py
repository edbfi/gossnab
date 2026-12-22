# SPDX-License-Identifier: AGPL-3.0-or-later
"""One build and its fallback (P-4, MRG-3, MRG-4)."""

lazy from collections.abc import Mapping
lazy from datetime import UTC, date, datetime, time, timedelta

import msgspec
from msgspec import Raw, Struct, structs

from gossnab.additions.selection import Selection, select_additions
from gossnab.assembly.merge import append
from gossnab.assembly.report import Faulty, Report
from gossnab.catalog.client import check_client_catalog
from gossnab.catalog.general import assemble, check_sections, section_ids, split
from gossnab.codex.evidence import live_tiers
from gossnab.codex.selection import CodexSelection, select_codex
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.codex.evidence import Evidence
lazy from gossnab.config.settings import ManualModel, Sections
lazy from gossnab.sources.models_dev import MetadataSnapshot, Provider


class Confirmation(Struct, frozen=True, kw_only=True):
    """What Google's Ultra page listed, and until when that counts (ULT-3)."""

    ids: tuple[str, ...]
    until: datetime


class Inputs(Struct, frozen=True, kw_only=True):
    """Everything a build depends on."""

    now: datetime
    general: GeneralSnapshot | None
    client: ClientSnapshot | None
    metadata: MetadataSnapshot | None
    confirmation: Confirmation | None
    # What connected Codex accounts have confirmed; None while the module is inactive (CDX-19).
    evidence: Evidence | None
    sections: Sections
    models: tuple[ManualModel, ...]


DAY = timedelta(days=1)
NOTHING = Report(selection=None, faulty=(), codex=CodexSelection())


class Build(Struct, frozen=True, kw_only=True):
    """Each document is None until its official snapshot exists."""

    general: bytes | None
    client: bytes | None
    report: Report
    # When the same inputs would give another result (ARC-2).
    deadline: datetime | None
    # Why additions had to be left out, if they had to.
    failure: Exception | None = None


def build(inputs: Inputs) -> Build:
    """Build with all additions, else without those of Codex, else without any.

    Raise if even the official documents alone cannot be built.
    """
    if inputs.confirmation is not None and inputs.now >= inputs.confirmation.until:
        inputs = structs.replace(inputs, confirmation=None)
    client = None if inputs.client is None else bytes(inputs.client.document)
    if inputs.general is None:
        return Build(general=None, client=client, report=NOTHING, deadline=None)
    # What fails now may work tomorrow, and a release date may have come by then. It may also work
    # once a tier with too large templates has expired.
    tiers = live_tiers(inputs.evidence, inputs.now).values()
    tomorrow = datetime.combine(inputs.now.astimezone(UTC).date() + DAY, time(), UTC)
    retry = min((tier.until for tier in tiers if tier.models), default=tomorrow)
    retry = min(retry, tomorrow)
    failure: Exception | None = None
    attempts = (
        [inputs] if inputs.evidence is None else [inputs, structs.replace(inputs, evidence=None)]
    )
    for attempt in attempts:
        try:
            result = _with_additions(attempt, inputs.general, client)
        except Exception as error:  # an unforeseen one must not cost the official data either (P-2)
            failure = failure or error
        else:
            if failure is None:
                return result
            deadline = min(result.deadline or retry, retry)
            return structs.replace(result, deadline=deadline, failure=failure)
    until = retry if inputs.confirmation is None else inputs.confirmation.until
    return Build(
        general=_checked(inputs.general.sections),
        client=client,
        report=NOTHING,
        deadline=min(until, retry),
        failure=failure,
    )


def _with_additions(inputs: Inputs, general: GeneralSnapshot, client: bytes | None) -> Build:
    official = general.sections
    selection = _select(inputs, official)
    codex = select_codex(
        inputs.evidence,
        official,
        inputs.client,
        sections=inputs.sections.codex,
        manual={
            name: {addition.id for addition in additions}
            for name, additions in selection.additions.items()
        },
        now=inputs.now,
    )
    entries, faulty = _sort_out(selection)
    for name, additions in codex.additions.items():
        entries.setdefault(name, []).extend((None, a.id, a.entry) for a in additions)
    ordered = {
        name: [entry for _, _, entry in sorted(added, key=_position)]
        for name, added in entries.items()
    }
    if client is not None and codex.templates:
        client = _with_templates(client, codex.templates)
    until = None if inputs.confirmation is None else inputs.confirmation.until
    deadlines = [until, selection.next_release, codex.deadline]
    return Build(
        general=_checked(append(official, ordered)),
        client=client,
        report=Report(selection=selection, faulty=faulty, codex=codex),
        deadline=min((deadline for deadline in deadlines if deadline is not None), default=None),
    )


def _with_templates(client: bytes, templates: tuple[Raw, ...]) -> bytes:
    """Append the templates, or raise ValueError if CPA would reject the result (CDX-23)."""
    members = msgspec.json.decode(client, type=dict[str, Raw])
    body = msgspec.json.encode(append(members, {"models": templates}))
    check_client_catalog(body)
    return body


def _position(added: tuple[date | None, str, Raw]) -> tuple[date, str]:
    """Order by release date, then ID; entries without a date come last (MRG-1)."""
    released, name, _ = added
    return released or date.max, name


def _select(inputs: Inputs, official: Mapping[str, Raw]) -> Selection:
    providers: Mapping[str, Provider] = inputs.metadata.providers if inputs.metadata else {}
    return select_additions(
        official,
        {name: provider.records for name, provider in providers.items()},
        {
            name: {skipped.id: skipped.released for skipped in provider.skipped}
            for name, provider in providers.items()
        },
        sections=inputs.sections.automatic,
        models=inputs.models,
        confirmed=None if inputs.confirmation is None else inputs.confirmation.ids,
        now=inputs.now,
    )


def _sort_out(
    selection: Selection,
) -> tuple[dict[str, list[tuple[date | None, str, Raw]]], tuple[Faulty, ...]]:
    """Check every addition on its own, so that a faulty one costs only itself (MRG-4)."""
    sound: dict[str, list[tuple[date | None, str, Raw]]] = {}
    faulty: list[Faulty] = []
    for name, additions in selection.additions.items():
        for addition in additions:
            try:
                _ = section_ids(Raw(b"[" + bytes(addition.entry) + b"]"))
            except ValueError as error:
                faulty.append(Faulty(section=name, addition=addition, reason=str(error)))
            else:
                entry = (addition.released, addition.id, addition.entry)
                sound.setdefault(name, []).append(entry)
    return sound, tuple(faulty)


def _checked(sections: Mapping[str, Raw]) -> bytes:
    """Return the document if it passes what official input has to pass (MRG-3)."""
    body = assemble(sections)
    check_sections(split(body))
    return body
