# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invariants 2, 3, 5 and 6 of additions, over generated records and catalogs."""

from datetime import date, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st
from msgspec import Raw, structs
from tests.support.catalogs import general
from tests.unit.additions.records import NOW

from gossnab.additions.selection import Selection, select_additions
from gossnab.catalog.general import section_ids, split
from gossnab.catalog.sections import AUTOMATIC, PROVIDERS
from gossnab.config.settings import AutomaticSection, ManualEntry, ManualModel
from gossnab.sources.models_dev import Record

GOOGLE = ("aistudio", "gemini", "google-ultra", "vertex")
# Few names in many spellings, so that aliases, official IDs and manual models often meet.
IDS = [
    f"{family}{number}{suffix}"
    for family in ("claude-", "gemini-")
    for number in range(4)
    for suffix in ("", "-20261201", "-20261215", "-latest")
]
SETTINGS = {name: AutomaticSection(exclude=frozenset({"gemini-3"})) for name in AUTOMATIC}

ids = st.sampled_from(IDS)
modalities = st.sampled_from([("text",), ("text", "image"), ("audio",)])
records = st.builds(
    Record,
    id=ids | st.integers(0, 20).map("gemini-new-{}".format),
    name=st.text(min_size=1, max_size=3),
    release_date=st.integers(-5, 90).map(lambda days: date(2026, 9, 30) + timedelta(days=days)),
    context=st.integers(10, 2**63),
    output=st.integers(0, 12),
    input_modalities=modalities,
    output_modalities=st.just(("text",)) | modalities,
    status=st.sampled_from([None, None, "beta", "alpha"]),
    reasoning=st.none() | st.booleans(),
    efforts=st.none() | st.lists(st.sampled_from(["none", "low", "max", "odd"])).map(tuple),
    toggle=st.booleans(),
    budget=st.none() | st.just((1, 2)),
)
record_lists = st.lists(records, max_size=25, unique_by=lambda record: record.id)
catalogs = st.fixed_dictionaries(
    {name: st.lists(ids, max_size=3, unique=True) for name in ("claude", *GOOGLE)}
).map(lambda sections: split(general(**sections)))
manual_models = st.lists(
    st.builds(ManualModel, section=st.sampled_from(GOOGLE), id=ids, provider=st.just("google"))
    | st.builds(
        ManualModel,
        section=st.sampled_from(["claude", "codex-pro", *GOOGLE]),
        id=ids,
        entry=st.just(ManualEntry(context_length=9, max_completion_tokens=5)),
    ),
    max_size=4,
    unique_by=lambda model: (model.section, model.id),
)


def select(
    official: dict[str, Raw],
    found: list[Record],
    models: list[ManualModel],
    skipped: tuple[str, ...] = (),
) -> Selection:
    return select_additions(
        official,
        {provider: {record.id: record for record in found} for provider in PROVIDERS},
        dict.fromkeys(PROVIDERS, dict.fromkeys(skipped)),
        removed={},
        sections=SETTINGS,
        models=models,
        confirmed=set(IDS[::2]),
        now=NOW,
    )


@settings(max_examples=100, deadline=None)
@given(catalogs, record_lists, manual_models)
def test_invariants_2_and_3_ids_are_unique_and_not_official(
    official: dict[str, Raw], found: list[Record], models: list[ManualModel]
) -> None:
    selection = select(official, found, models)
    for name, additions in selection.additions.items():
        # CPA's rules hold for the additions together, and they include unique IDs.
        together = Raw(b"[" + b",".join(bytes(a.entry) for a in additions) + b"]")
        added = section_ids(together)
        assert added == {addition.id for addition in additions}
        assert added.isdisjoint(section_ids(official.get(name)))
        rejected = {rejection.id for rejection in selection.rejections.get(name, ())}
        assert rejected.isdisjoint(a.id for a in additions if a.origin == "metadata")


@settings(max_examples=100, deadline=None)
@given(st.data(), catalogs, record_lists, manual_models)
def test_invariant_5_input_order_does_not_matter(
    data: st.DataObject, official: dict[str, Raw], found: list[Record], models: list[ManualModel]
) -> None:
    shuffled = data.draw(st.permutations(found))
    first = select(official, found, models)
    second = select(official, shuffled, data.draw(st.permutations(models)))
    assert first.additions == second.additions
    assert first.rejections == second.rejections


@settings(max_examples=100, deadline=None)
@given(catalogs, record_lists, manual_models, records, st.booleans())
def test_invariant_6_a_malformed_record_changes_no_other_addition(
    official: dict[str, Raw],
    found: list[Record],
    models: list[ManualModel],
    extra: Record,
    readable: bool,
) -> None:
    others = [record for record in found if record.id != extra.id]
    malformed = structs.replace(extra, output=extra.context + 1)
    before = select(official, others, models).additions
    if readable:
        after = select(official, [malformed, *others], models)
    else:
        after = select(official, others, models, skipped=(extra.id,))
    assert after.additions == before
