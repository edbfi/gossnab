# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, date, datetime, timedelta, timezone
lazy from collections.abc import Collection

import pytest
from msgspec import structs
from tests.unit.additions.records import NOW, RECORD

from gossnab.additions.admission import Admission, Reason, admit
from gossnab.catalog.sections import SECTIONS
from gossnab.config.settings import AutomaticSection
lazy from gossnab.sources.models_dev import Record


def judge(
    *records: Record,
    section: str = "gemini",
    skipped: tuple[str, ...] = (),
    official: Collection[str] = ("model-a",),
    exclude: Collection[str] = (),
    confirmed: Collection[str] | None = None,
    now: datetime = NOW,
) -> Admission:
    rules = SECTIONS[section].automatic
    assert rules is not None
    settings = AutomaticSection(exclude=frozenset(exclude))
    return admit(
        rules,
        records,
        dict.fromkeys(skipped),
        official=official,
        settings=settings,
        confirmed=confirmed,
        now=now,
    )


def named(name: str) -> Record:
    return structs.replace(RECORD, id=name)


def admitted(result: Admission) -> list[str]:
    return [record.id for record in result.admitted]


def reasons(result: Admission) -> dict[str, Reason]:
    return {rejection.id: rejection.reason for rejection in result.rejected}


def test_7_2_a_released_model_is_admitted() -> None:
    result = judge(RECORD)
    assert admitted(result) == [RECORD.id]
    assert (result.rejected, result.next_release) == ((), None)


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        (structs.replace(RECORD, id=" gemini-x"), "invalid_record"),
        (structs.replace(RECORD, id=""), "invalid_record"),
        (structs.replace(RECORD, name=" "), "invalid_record"),
        (structs.replace(RECORD, output=0), "invalid_record"),
        (structs.replace(RECORD, output=RECORD.context), None),
        (structs.replace(RECORD, output=RECORD.context + 1), "invalid_record"),
        (structs.replace(RECORD, context=2**63), "invalid_record"),
        (structs.replace(RECORD, status="beta"), None),
        (structs.replace(RECORD, status="alpha"), "status"),
        (structs.replace(RECORD, status="deprecated"), "status"),
        (structs.replace(RECORD, release_date=date(2026, 9, 30)), "release_date"),
        (structs.replace(RECORD, release_date=date(2026, 10, 1)), None),
        (structs.replace(RECORD, release_date=date(2026, 12, 23)), None),
        (structs.replace(RECORD, release_date=date(2026, 12, 24)), "release_date"),
        (structs.replace(RECORD, input_modalities=("image", "text")), None),
        (structs.replace(RECORD, input_modalities=("image",)), "modality"),
        # Example 4
        (structs.replace(RECORD, output_modalities=("text", "audio")), "modality"),
        (structs.replace(RECORD, output_modalities=()), "modality"),
    ],
)
def test_adm_1_and_5_to_7_records(record: Record, reason: Reason | None) -> None:
    result = judge(record)
    assert reasons(result) == ({} if reason is None else {record.id: reason})
    assert admitted(result) == ([record.id] if reason is None else [])


def test_adm_1_unreadable_records_are_listed() -> None:
    result = judge(RECORD, skipped=("broken",))
    assert reasons(result) == {"broken": "invalid_record"}
    assert admitted(result) == [RECORD.id]


def test_adm_2_and_3_known_and_unwanted_ids() -> None:
    records = named("gemini-a"), named("gemini-b")
    result = judge(*records, official={"gemini-a"}, exclude={"gemini-b"})
    assert reasons(result) == {"gemini-a": "official", "gemini-b": "excluded"}


@pytest.mark.parametrize(
    ("candidate", "official", "alias"),
    [
        # Example 5
        ("claude-example-6", "claude-example-6-20261201", True),
        ("claude-example-6-20261201", "claude-example-6", True),
        ("claude-example-6", "claude-example-6-latest", True),
        ("claude-example-6-20261201", "claude-example-6-20260101", True),
        ("claude-example-6", "claude-example-6-2026120", False),
        ("claude-example-6", "claude-example-6-fast", False),
        ("claude-example-6", "claude-example-60", False),
    ],
)
def test_adm_4_aliases_of_official_ids(candidate: str, official: str, alias: bool) -> None:
    result = judge(named(candidate), section="claude", official={official})
    assert reasons(result) == ({candidate: "alias"} if alias else {})


@pytest.mark.parametrize(
    ("names", "best"),
    [
        (["claude-x-20261201", "claude-x", "claude-x-latest"], "claude-x"),
        (["claude-x-20261201", "claude-x-20261115", "claude-x-latest"], "claude-x-20261201"),
        (["claude-x-20261201", "claude-x-20261215", "claude-x-20261101"], "claude-x-20261215"),
    ],
)
def test_adm_4_one_of_several_candidates_continues(names: list[str], best: str) -> None:
    result = judge(*map(named, names), section="claude")
    assert admitted(result) == [best]
    assert reasons(result) == dict.fromkeys(set(names) - {best}, "alias")


def test_adm_4_only_ids_that_could_be_added_replace_an_alias() -> None:
    dated = named("claude-x-20261201")
    plain = named("claude-x")
    broken = structs.replace(plain, output=0)
    assert admitted(judge(broken, dated, section="claude")) == [dated.id]
    # Excluding the plain name excludes the model, a dated name only that version (ADM-3).
    assert not admitted(judge(plain, dated, section="claude", exclude={plain.id}))
    assert admitted(judge(plain, dated, section="claude", exclude={dated.id})) == [plain.id]
    old = structs.replace(plain, release_date=date(2025, 1, 1))
    assert reasons(judge(old, dated, section="claude")) == {
        plain.id: "release_date",
        dated.id: "alias",
    }


def test_adm_6_a_future_release_is_a_deadline() -> None:
    soon = structs.replace(RECORD, release_date=date(2026, 12, 25))
    later = structs.replace(named("gemini-later"), release_date=date(2027, 1, 5))
    result = judge(later, soon)
    deadline = datetime(2026, 12, 24, tzinfo=UTC)
    assert result.next_release == deadline
    assert admitted(judge(soon, now=deadline - timedelta(seconds=1))) == []
    assert admitted(judge(soon, now=deadline)) == [soon.id]
    # The day is that of UTC, whatever the clock's time zone.
    assert admitted(judge(soon, now=deadline.astimezone(timezone(-timedelta(hours=5))))) == [
        soon.id
    ]


@pytest.mark.parametrize(
    ("section", "name", "matches"),
    [
        ("claude", "claude-example-6", True),
        ("claude", "claude-example-6.1", False),
        ("claude", "claude-example-6@default", False),
        ("claude", "claude", False),
        ("claude", "gemini-example-5", False),
        ("gemini", "gemini-5.5-example-preview", True),
        ("gemini", "gemini-example-lively", True),
        ("gemini", "gemini-example-live", False),
        ("aistudio", "gemini-tts-5", False),
        ("vertex", "gemini-example-latest", False),
        ("vertex", "gemma-example", False),
        ("gemini", "gemini-example-", False),
        ("copilot", "example-1.5-live", True),
        ("copilot", "example/one", False),
        ("copilot", "Example", False),
    ],
)
def test_adm_8_id_patterns(section: str, name: str, matches: bool) -> None:
    result = judge(named(name), section=section)
    assert reasons(result) == ({} if matches else {name: "id_pattern"})


@pytest.mark.parametrize(
    ("confirmed", "official", "reason"),
    [
        ({RECORD.id}, {"model-a"}, None),
        # Example 22
        ({"gemini-other"}, {"model-a"}, "not_confirmed"),
        (None, {"model-a"}, "not_confirmed"),
        ({RECORD.id}, set[str](), "official_empty"),
    ],
)
def test_adm_9_ultra_needs_confirmation(
    confirmed: set[str] | None, official: set[str], reason: Reason | None
) -> None:
    result = judge(RECORD, section="google-ultra", official=official, confirmed=confirmed)
    assert reasons(result) == ({} if reason is None else {RECORD.id: reason})


def test_adm_10_the_newest_ten_by_date_then_id() -> None:
    newest = structs.replace(named("gemini-z"), release_date=date(2026, 12, 20))
    others = [named(f"gemini-{letter}") for letter in "abcdefghijk"]
    unfit = structs.replace(named("gemini-0"), release_date=date(2026, 12, 21), status="alpha")
    result = judge(unfit, *reversed(others), newest)
    assert admitted(result) == ["gemini-z", *(f"gemini-{letter}" for letter in "abcdefghi")]
    assert reasons(result) == {"gemini-0": "status", "gemini-j": "limit", "gemini-k": "limit"}
