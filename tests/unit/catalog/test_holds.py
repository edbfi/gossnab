# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from datetime import UTC, datetime, timedelta
lazy from collections.abc import Iterable

import msgspec
import pytest
from msgspec import Raw

from gossnab.catalog.general import check_sections
from gossnab.catalog.holds import GeneralSnapshot, Rejection, accept
from gossnab.catalog.sections import CONSUMED
from gossnab.catalog.strict_json import MAX_BYTES

START = datetime(2026, 12, 1, tzinfo=UTC)
DAY = timedelta(hours=24)
ALMOST = DAY - timedelta(microseconds=1)
NOW = timedelta()
INVALID = Raw(b"[null]")
EMPTY = Raw(b"[]")


def section(ids: Iterable[str], padding: int = 0) -> Raw:
    return Raw(json.dumps([{"id": name, "padding": "x" * padding} for name in ids]).encode())


def document(**changes: Raw | None) -> dict[str, Raw]:
    """Return a full document; None leaves a section out."""
    sections = {name: section(["a", "b"]) for name in sorted(CONSUMED)} | changes
    return {name: raw for name, raw in sections.items() if raw is not None}


def fetch(
    previous: GeneralSnapshot | None,
    sections: dict[str, Raw],
    after: timedelta = NOW,
    etag: str = "new",
) -> GeneralSnapshot:
    result = accept(previous, sections, etag=etag, now=START + after, empty_since=None)
    assert isinstance(result, GeneralSnapshot)
    return result


def test_holds_only_the_invalid_section() -> None:
    first = fetch(None, document())
    gemini = section(["a", "b", "c"])
    second = fetch(first, document(claude=section(["a", "a"]), gemini=gemini))
    assert second.sections == document(gemini=gemini)
    assert second.holds.keys() == {"claude"}
    assert second.holds["claude"].since == START
    assert "duplicate" in second.holds["claude"].reason


def test_no_validator_is_sent_during_a_hold() -> None:
    first = fetch(None, document(), etag="A")
    assert first.validator == "A"
    second = fetch(first, document(claude=INVALID), etag="B")
    assert second.holds
    assert second.validator is None
    assert fetch(second, document(), etag="A") == first


@pytest.mark.parametrize(
    ("before", "after", "held"),
    [
        (section("a"), EMPTY, True),
        (section("a"), Raw(b"null"), True),
        (section("a"), None, True),
        (EMPTY, None, False),
        (section("abcdefgh"), section("abcd"), False),
        (section("abcdefgh"), section("abc"), True),
        (section("abcdefgh"), section("abcvwxyz"), True),
        (section("abcdefg"), section("a"), False),
        (section("a"), section("z"), False),
    ],
)
@pytest.mark.parametrize("name", ["claude", "meta", "google-ultra"])
def test_holds_a_section_that_lost_its_entries(
    name: str, before: Raw, after: Raw | None, *, held: bool
) -> None:
    first = GeneralSnapshot(sections=document(**{name: before}), holds={}, etag="old")
    second = fetch(first, document(**{name: after}))
    assert (name in second.holds) == held
    assert second.sections.get(name) == (before if held else after)


def test_a_fetch_after_24_hours_ends_the_hold() -> None:
    smaller = document(claude=EMPTY)
    held = fetch(fetch(None, document()), smaller)
    assert fetch(held, smaller, ALMOST).holds == held.holds
    released = fetch(held, smaller, DAY)
    assert not held.removed
    assert released == GeneralSnapshot(
        sections=smaller, holds={}, etag="new", removed={"claude": frozenset({"a", "b"})}
    )
    assert not fetch(released, document()).removed


def test_the_start_does_not_move_and_an_invalid_section_stays_held() -> None:
    state = fetch(fetch(None, document()), document(claude=EMPTY))
    for days, claude in enumerate([INVALID, section(["", "a"]), Raw(b"1")], start=1):
        state = fetch(state, document(claude=claude), days * DAY)
        assert state.holds["claude"].since == START
        assert state.sections == document()


def test_time_spent_invalid_does_not_count_towards_a_loss() -> None:
    first = fetch(None, document())
    state = fetch(fetch(first, document(claude=INVALID)), document(claude=EMPTY), DAY)
    assert state.sections == first.sections
    assert state.holds["claude"].since == START + DAY
    assert fetch(state, document(claude=EMPTY), 2 * DAY).sections["claude"] == EMPTY


def test_a_new_hold_starts_after_a_recovery() -> None:
    state = fetch(fetch(None, document()), document(claude=EMPTY))
    state = fetch(state, document(), ALMOST)
    assert not state.holds
    assert fetch(state, document(claude=EMPTY), DAY).holds["claude"].since == START + DAY


def test_an_invalid_section_without_a_predecessor_is_left_out() -> None:
    state = fetch(fetch(None, document()), document(devin=INVALID))
    assert state.sections == document()
    assert state.holds.keys() == {"devin"}


def test_the_legacy_section_may_always_disappear() -> None:
    first = fetch(None, document(devin=section("abcdefgh")))
    assert not fetch(first, document()).holds


@pytest.mark.parametrize(
    ("sections", "at_once", "after_a_day"),
    [
        (document(), True, True),
        (document(meta=None, **{"google-ultra": EMPTY}), True, True),
        ({"gemini": EMPTY}, False, True),
        (document(kimi=None), False, True),
        (document(claude=EMPTY), False, True),
        (document(meta=INVALID), False, False),
        (document(devin=INVALID), False, False),
    ],
)
def test_a_first_document_is_judged_as_a_whole(
    sections: dict[str, Raw], *, at_once: bool, after_a_day: bool
) -> None:
    for empty_since, accepted in [
        (None, at_once),
        (START - ALMOST, at_once),
        (START - DAY, after_a_day),
    ]:
        result = accept(None, sections, etag="new", now=START, empty_since=empty_since)
        if accepted:
            assert result == GeneralSnapshot(sections=sections, holds={}, etag="new")
        else:
            assert isinstance(result, Rejection)


def test_what_does_not_fit_changes_only_the_holds() -> None:
    big = section("a", MAX_BYTES * 2 // 3)
    first = fetch(None, document(claude=big, gemini=section("a")), etag="old")
    second = fetch(first, document(claude=EMPTY, gemini=EMPTY), etag="held")
    # Gemini's hold could end now, but Claude's old copy and the new Vertex do not fit together.
    third = fetch(second, document(claude=INVALID, gemini=EMPTY, vertex=big), DAY)
    assert (third.sections, third.etag) == (second.sections, second.etag)
    assert {name: hold.since for name, hold in third.holds.items()} == {
        "claude": START,
        "gemini": START,
    }
    fits = document(claude=INVALID, gemini=EMPTY)
    fourth = fetch(third, fits, DAY + timedelta(minutes=5))
    assert fourth.holds.keys() == {"claude"}
    assert fourth.sections == fits | {"claude": big}


def test_the_state_survives_a_restart() -> None:
    state = fetch(fetch(None, document()), document(claude=EMPTY, kimi=EMPTY))
    state = fetch(state, document(claude=EMPTY, kimi=INVALID), DAY)
    loaded = msgspec.json.decode(msgspec.json.encode(state), type=GeneralSnapshot)
    assert loaded == state
    assert loaded.sections["claude"] == EMPTY
    assert loaded.holds.keys() == {"kimi"}
    check_sections(loaded.sections)
    assert fetch(loaded, document(claude=EMPTY), DAY).holds == {}
