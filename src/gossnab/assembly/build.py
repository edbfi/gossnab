# SPDX-License-Identifier: AGPL-3.0-or-later
"""One build and its fallback (P-4, MRG-3, MRG-4)."""

lazy from collections.abc import Mapping
lazy from datetime import UTC, datetime, time, timedelta

from msgspec import Raw, Struct

from gossnab.additions.selection import Selection, select_additions
from gossnab.assembly.merge import append
from gossnab.assembly.report import Faulty, Report
from gossnab.catalog.general import assemble, check_sections, section_ids, split
lazy from gossnab.additions.entries import Addition
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.config.settings import AutomaticSection, ManualModel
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
    sections: Mapping[str, AutomaticSection]
    models: tuple[ManualModel, ...]


DAY = timedelta(days=1)
NOTHING = Report(selection=None, faulty=())


class Build(Struct, frozen=True, kw_only=True):
    """Each document is None until its official snapshot exists."""

    general: bytes | None
    client: bytes | None
    report: Report
    # When the same inputs would give another result (ARC-2).
    deadline: datetime | None
    # Why there are no additions, if they had to be left out.
    failure: Exception | None = None


def build(inputs: Inputs) -> Build:
    """Build with additions, or without any if that goes wrong; raise if even that fails."""
    client = None if inputs.client is None else bytes(inputs.client.document)
    if inputs.general is None:
        return Build(general=None, client=client, report=NOTHING, deadline=None)
    official = inputs.general.sections
    confirmation = inputs.confirmation
    if confirmation is not None and inputs.now >= confirmation.until:
        confirmation = None
    deadline = None if confirmation is None else confirmation.until
    try:
        selection = _select(inputs, official, confirmation)
        if selection.next_release is not None:
            deadline = min(deadline or selection.next_release, selection.next_release)
        sound, faulty = _sort_out(selection)
        entries = {name: [addition.entry for addition in added] for name, added in sound.items()}
        return Build(
            general=_checked(append(official, entries)),
            client=client,
            report=Report(selection=selection, faulty=faulty),
            deadline=deadline,
        )
    except Exception as error:  # an unforeseen one must not cost the official data either (P-2)
        general = _checked(official)
        # What failed may work tomorrow, and a release date may have come by then.
        tomorrow = datetime.combine(inputs.now.astimezone(UTC).date() + DAY, time(), UTC)
        deadline = min(deadline or tomorrow, tomorrow)
        return Build(
            general=general, client=client, report=NOTHING, deadline=deadline, failure=error
        )


def _select(
    inputs: Inputs, official: Mapping[str, Raw], confirmation: Confirmation | None
) -> Selection:
    providers: Mapping[str, Provider] = inputs.metadata.providers if inputs.metadata else {}
    return select_additions(
        official,
        {name: provider.records for name, provider in providers.items()},
        {
            name: {skipped.id: skipped.released for skipped in provider.skipped}
            for name, provider in providers.items()
        },
        sections=inputs.sections,
        models=inputs.models,
        confirmed=None if confirmation is None else confirmation.ids,
        now=inputs.now,
    )


def _sort_out(selection: Selection) -> tuple[dict[str, list[Addition]], tuple[Faulty, ...]]:
    """Check every addition on its own, so that a faulty one costs only itself (MRG-4)."""
    sound: dict[str, list[Addition]] = {}
    faulty: list[Faulty] = []
    for name, additions in selection.additions.items():
        for addition in additions:
            try:
                _ = section_ids(Raw(b"[" + bytes(addition.entry) + b"]"))
            except ValueError as error:
                faulty.append(Faulty(section=name, addition=addition, reason=str(error)))
            else:
                sound.setdefault(name, []).append(addition)
    return sound, tuple(faulty)


def _checked(sections: Mapping[str, Raw]) -> bytes:
    """Return the document if it passes what official input has to pass (MRG-3)."""
    body = assemble(sections)
    check_sections(split(body))
    return body
