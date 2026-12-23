# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, date, datetime
lazy from collections.abc import Collection

import msgspec
import pytest
from msgspec import structs
from tests.support.catalogs import general
from tests.unit.additions.records import NOW, RECORD, fields

from gossnab.additions.admission import Reason
from gossnab.additions.selection import Selection, select_additions
from gossnab.catalog.general import split
from gossnab.catalog.sections import AUTOMATIC
from gossnab.config.settings import AutomaticSection, ManualEntry, ManualModel, ManualThinking
lazy from gossnab.sources.models_dev import Record

DEFAULTS = {name: AutomaticSection() for name in AUTOMATIC}
DESCRIBED = ManualEntry(context_length=9, max_completion_tokens=5)


def select(
    *models: ManualModel,
    official: bytes | None = None,
    google: Collection[Record] = (RECORD,),
    skipped: Collection[str] = (),
    confirmed: Collection[str] | None = None,
    sections: dict[str, AutomaticSection] | None = None,
) -> Selection:
    return select_additions(
        split(official or general()),
        {"google": {record.id: record for record in google}},
        {"google": dict.fromkeys(skipped)},
        removed={},
        sections=DEFAULTS | (sections or {}),
        models=models,
        confirmed=confirmed,
        now=NOW,
    )


def added(selection: Selection) -> dict[str, list[str]]:
    return {name: [a.id for a in found] for name, found in selection.additions.items() if found}


def entry(selection: Selection, section: str) -> dict[str, object]:
    (addition,) = selection.additions[section]
    assert addition.origin == "manual"
    return fields(addition)


def manual(section: str, name: str = RECORD.id, *, entry: ManualEntry | None = None) -> ManualModel:
    provider = "google" if entry is None else None
    return ManualModel(section=section, id=name, provider=provider, entry=entry)


@pytest.mark.parametrize(
    ("confirmed", "sections", "rejected"),
    [
        ({RECORD.id}, ["aistudio", "gemini", "google-ultra"], dict[str, Reason]()),
        (set[str](), ["aistudio", "gemini"], {RECORD.id: "not_confirmed"}),
    ],
)
def test_a_new_gemini_model(
    confirmed: set[str], sections: list[str], rejected: dict[str, Reason]
) -> None:
    selection = select(confirmed=confirmed)
    assert sorted(added(selection)) == sections
    assert {r.id: r.reason for r in selection.rejections["google-ultra"]} == rejected


def test_oldest_first_then_by_id_and_undated_last() -> None:
    newer = structs.replace(RECORD, id="gemini-a", release_date=date(2026, 12, 2))
    same_day = structs.replace(RECORD, id="gemini-b")
    selection = select(
        manual("gemini", "0-second", entry=DESCRIBED),
        manual("gemini", "0-first", entry=DESCRIBED),
        google=[newer, RECORD, same_day],
    )
    assert added(selection)["gemini"] == [
        *("gemini-b", RECORD.id, "gemini-a"),
        *("0-first", "0-second"),
    ]


def test_sections_can_be_switched_off_but_keep_manual_models() -> None:
    off = {name: AutomaticSection(enabled=False) for name in ("gemini", "aistudio")}
    selection = select(manual("gemini"), sections=off)
    assert added(selection) == {"gemini": [RECORD.id]}
    assert "gemini" not in selection.rejections


def test_the_earliest_future_release_is_the_deadline() -> None:
    upcoming = structs.replace(RECORD, release_date=date(2027, 1, 5))
    assert select(google=[upcoming]).next_release == datetime(2027, 1, 4, tzinfo=UTC)
    assert select().next_release is None


def test_metadata_for_another_section_skips_the_other_rules() -> None:
    old = structs.replace(
        RECORD, id="Gemini Old", release_date=date(2020, 1, 1), status="deprecated"
    )
    selection = select(manual("vertex", old.id), google=[old])
    built = entry(selection, "vertex")
    assert (built["name"], built["type"], built["context_length"]) == (old.id, "gemini", 1_000_000)
    assert selection.additions["vertex"][0].released == old.release_date


@pytest.mark.parametrize("support", [True, False])
def test_manual_web_search_is_specific_to_one_section_and_model(support: bool) -> None:
    model = manual("gemini")
    expected = entry(select(model), "gemini")
    assert "native_capabilities" not in expected
    override = structs.replace(model, web_search=support)
    selection = select(override)
    assert entry(selection, "gemini") == expected | {"native_capabilities": {"web_search": support}}
    assert "native_capabilities" not in fields(selection.additions["aistudio"][0])
    assert not select(override, official=general(gemini=[model.id])).additions["gemini"]


def test_defaults_and_given_fields() -> None:
    plain = entry(select(manual("codex-pro", "example", entry=DESCRIBED)), "codex-pro")
    assert plain == {
        "id": "example",
        "object": "model",
        "owned_by": "openai",
        "type": "openai",
        "display_name": "example",
        "description": "example",
        "context_length": 9,
        "max_completion_tokens": 5,
        "supportedInputModalities": ["text"],
        "supportedOutputModalities": ["text"],
    }
    given = structs.replace(
        DESCRIBED,
        display_name="Example",
        owned_by="someone",
        supportedInputModalities=["image"],
        thinking=ManualThinking(levels=["low"], zero_allowed=False),
    )
    full = entry(select(manual("vertex", "example", entry=given)), "vertex")
    assert (full["display_name"], full["description"]) == ("Example", "Example")
    assert (full["owned_by"], full["name"]) == ("someone", "example")
    assert full["supportedInputModalities"] == ["image"]
    assert full["thinking"] == {"zero_allowed": False, "levels": ["low"]}


def test_manual_replaces_automatic_and_official_replaces_both() -> None:
    model = manual("gemini", entry=DESCRIBED)
    assert entry(select(model), "gemini")["context_length"] == 9
    selection = select(model, official=general(gemini=[RECORD.id]))
    assert selection.additions["gemini"] == ()
    assert [(u.section, u.id, u.reason) for u in selection.unused_manual] == [
        ("gemini", RECORD.id, "official")
    ]


def test_a_failing_manual_model_affects_nothing_else() -> None:
    invalid = structs.replace(RECORD, id="gemini-invalid", output=0)
    google = [RECORD, invalid]
    selection = select(
        manual("vertex", "gemini-missing"),
        manual("vertex", "gemini-unreadable"),
        manual("vertex", invalid.id),
        manual("vertex"),
        google=google,
        skipped=["gemini-unreadable"],
    )
    assert [(u.id, u.reason) for u in selection.unused_manual] == [
        ("gemini-missing", "not_found"),
        ("gemini-unreadable", "invalid_record"),
        ("gemini-invalid", "invalid_record"),
    ]
    without = select(manual("vertex"), google=google, skipped=["gemini-unreadable"])
    assert msgspec.json.encode(selection.additions) == msgspec.json.encode(without.additions)
    assert added(selection)["vertex"] == [RECORD.id]


@pytest.mark.parametrize("described", [None, DESCRIBED])
def test_ultra_stays_empty_but_needs_no_confirmation(described: ManualEntry | None) -> None:
    model = manual("google-ultra", entry=described)
    assert added(select(model))["google-ultra"] == [RECORD.id]
    selection = select(model, official=general(**{"google-ultra": list[str]()}))
    assert [u.reason for u in selection.unused_manual] == ["official_empty"]
    assert selection.additions["google-ultra"] == ()
