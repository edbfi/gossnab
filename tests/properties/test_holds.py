# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invariants of accepting general catalogs, over generated histories."""

import json
import string
from datetime import UTC, datetime, timedelta

import msgspec
from hypothesis import given, settings
from hypothesis import strategies as st
from msgspec import Raw

from gossnab.catalog.general import assemble, check_sections, section_ids, split
from gossnab.catalog.holds import GeneralSnapshot, accept
from gossnab.catalog.sections import CONSUMED

START = datetime(2026, 12, 1, tzinfo=UTC)
FULL = {name: Raw(b'[{"id": "a"}]') for name in sorted(CONSUMED)}
VARIED = ["claude", "meta", "devin"]
INVALID = ["[null]", '[{"id": ""}]', '[{"id": "a"}, {"id": "a "}]', "{}"]
# Spellings that decoding and encoding again would change.
ODD_VALUES = ["1.50", "1E5", "123456789012345678901234567890", r'"\u00e9\/"', '{ "b":1,"a" :[ ] }']

odd = st.sampled_from(ODD_VALUES) | st.text(max_size=5).map(json.dumps)


@st.composite
def valid_sections(draw: st.DrawFn) -> str:
    ids = draw(st.lists(st.sampled_from(string.ascii_lowercase[:12]), unique=True, max_size=12))
    entries = [f'{{"id": "{name}",  "x-new": {draw(odd)}}}' for name in ids]
    return f"[ {' , '.join(entries)} ]"


@st.composite
def documents(draw: st.DrawFn) -> dict[str, Raw]:
    sections = dict(FULL)
    for name in draw(st.permutations(VARIED)):
        _ = sections.pop(name, None)
        text = draw(st.none() | valid_sections() | st.sampled_from(INVALID))
        if text is not None:
            sections[name] = Raw(text.encode())
    for name in draw(st.sets(st.sampled_from(["new-a", "new-b"]))):
        sections[name] = Raw(draw(odd).encode())
    return sections


@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(documents(), st.integers(0, 30)), min_size=1, max_size=6))
def test_holds_and_assembly(history: list[tuple[dict[str, Raw], int]]) -> None:
    now = START
    state = GeneralSnapshot(sections=FULL, holds={}, etag="0")
    seen = {"a"}
    for sections, hours in history:
        now += timedelta(hours=hours)
        before = state
        result = accept(before, sections, etag="1", now=now, empty_since=None)
        assert isinstance(result, GeneralSnapshot)
        state = result

        for name, hold in state.holds.items():
            old = before.holds.get(name)
            if old is None or (old.invalid and not hold.invalid):
                assert hold.since == now
            else:
                assert hold.since == old.since
            assert state.sections.get(name) == before.sections.get(name)
        for name in (sections.keys() | state.sections.keys()) - state.holds.keys():
            assert state.sections.get(name) == sections.get(name)
        for name in before.holds.keys() - state.holds.keys():
            waited = now - before.holds[name].since
            emptied = section_ids(before.sections.get(name)) and not section_ids(sections.get(name))
            assert name not in CONSUMED or not emptied or waited >= timedelta(hours=24)
        assert (state.validator is None) == bool(state.holds)

        current = section_ids(state.sections.get("claude"))
        seen.update(current)
        assert state.removed.get("claude", frozenset()) == seen - current
        assert state.removed.keys() <= {"claude"}
        check_sections(state.sections)
        assert list(split(assemble(state.sections)).items()) == list(state.sections.items())
        assert msgspec.json.decode(msgspec.json.encode(state), type=GeneralSnapshot) == state
