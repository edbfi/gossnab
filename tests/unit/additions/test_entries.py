# SPDX-License-Identifier: AGPL-3.0-or-later
import json
lazy from collections.abc import Mapping

import pytest
from msgspec import Raw, structs
from tests.unit.additions.records import RECORD, fields

from gossnab.additions.entries import build_addition, official_entries
lazy from gossnab.additions.entries import Addition
lazy from gossnab.sources.models_dev import Record


def build(section: str, record: Record = RECORD, **official: Mapping[str, object]) -> Addition:
    """Build an entry while the given sections each have one official entry."""
    sections = {name: Raw(json.dumps([entry]).encode()) for name, entry in official.items()}
    return build_addition(section, record, official_entries(sections), origin="metadata")


def test_a_claude_entry_in_full() -> None:
    record = structs.replace(
        RECORD,
        id="claude-example-6",
        name="Claude Example 6",
        input_modalities=("pdf", "image", "text"),
        efforts=("low", "medium", "high", "xhigh", "max"),
    )
    addition = build("claude", record)
    # The order of the fields matters too.
    assert bytes(addition.entry).decode() == (
        '{"id":"claude-example-6","object":"model","owned_by":"anthropic","type":"claude",'
        '"display_name":"Claude Example 6","description":"Claude Example 6","created":1796083200,'
        '"context_length":1000000,"max_completion_tokens":32768,'
        '"supportedInputModalities":["text","image"],"supportedOutputModalities":["text"],'
        '"thinking":{"zero_allowed":false,"dynamic_allowed":true,'
        '"levels":["low","medium","high","xhigh","max"]}}'
    )
    assert (addition.donor, addition.released, addition.notes) == (None, record.release_date, ())


@pytest.mark.parametrize(
    ("section", "owned_by", "kind", "name"),
    [
        ("gemini", "google", "gemini", "models/gemini-example-5"),
        ("aistudio", "google", "gemini", "models/gemini-example-5"),
        ("vertex", "google", "gemini", "gemini-example-5"),
        ("google-ultra", "google", "google-ultra", "models/gemini-example-5"),
        ("copilot", "copilot", "copilot", None),
    ],
)
def test_fields_that_depend_on_the_section(
    section: str, owned_by: str, kind: str, name: str | None
) -> None:
    everything = ("video", "audio", "image", "text")
    entry = fields(build(section, structs.replace(RECORD, input_modalities=everything)))
    assert (entry["owned_by"], entry["type"], entry.get("name")) == (owned_by, kind, name)
    count = 2 if section == "copilot" else 4
    assert entry["supportedInputModalities"] == ["text", "image", "audio", "video"][:count]


DONOR: dict[str, object] = {
    "id": RECORD.id,
    "display_name": "Example",
    "description": "Prose",
    "context_length": 2_000_000,
    "max_completion_tokens": 65_536,
    "inputTokenLimit": 1,
    "outputTokenLimit": 1,
    "supportedInputModalities": ["audio", "text"],
    "thinking": {"min": 1, "max": 9, "levels": ["low"], "modes": None},
    "native_capabilities": {"web_search": True},
}


def test_a_donor_comes_before_the_record() -> None:
    addition = build("gemini", aistudio=DONOR)
    entry = fields(addition)
    assert addition.donor == "aistudio"
    assert (entry["context_length"], entry["max_completion_tokens"]) == (2_000_000, 65_536)
    assert (entry["display_name"], entry["description"]) == ("Example", "Example")
    assert entry["supportedInputModalities"] == ["text", "audio"]
    assert entry["thinking"] == {"min": 1, "max": 9, "levels": ["low"]}
    assert "native_capabilities" not in entry


def test_what_a_donor_lacks_comes_from_older_fields_or_the_record() -> None:
    older = {"id": RECORD.id, "inputTokenLimit": 5, "outputTokenLimit": 4, "context_length": 0}
    entry = fields(build("gemini", vertex=older))
    assert (entry["context_length"], entry["max_completion_tokens"]) == (5, 4)
    assert (entry["display_name"], entry["supportedInputModalities"]) == (RECORD.name, ["text"])
    assert entry["thinking"] == {"zero_allowed": False, "levels": ["low", "high"]}
    empty = fields(build("gemini", vertex={"id": RECORD.id}))
    assert (empty["context_length"], empty["max_completion_tokens"]) == (1_000_000, 32_768)


@pytest.mark.parametrize(
    ("section", "official", "donor"),
    [
        ("gemini", ["vertex", "aistudio"], "aistudio"),
        ("aistudio", ["vertex", "gemini"], "gemini"),
        ("vertex", ["aistudio", "gemini"], "gemini"),
        ("google-ultra", ["vertex", "aistudio", "gemini"], "gemini"),
        ("google-ultra", ["vertex", "aistudio"], "aistudio"),
        ("gemini", ["google-ultra"], None),
        ("copilot", ["gemini"], None),
    ],
)
def test_donor_order(section: str, official: list[str], donor: str | None) -> None:
    sections = official_entries({name: Raw(json.dumps([DONOR]).encode()) for name in official})
    assert build_addition(section, RECORD, sections, origin="metadata").donor == donor


def test_the_output_never_exceeds_a_context_from_another_source() -> None:
    donor = {"id": RECORD.id, "context_length": 1000}
    entry = fields(build("gemini", aistudio=donor))
    assert (entry["context_length"], entry["max_completion_tokens"]) == (1000, 1000)


def test_vertex_takes_no_thinking_from_a_donor() -> None:
    addition = build("vertex", gemini=DONOR)
    assert addition.donor == "gemini"
    assert fields(addition)["thinking"] == {"zero_allowed": False, "levels": ["low", "high"]}


@pytest.mark.parametrize(
    ("reasoning", "notes"),
    [(None, ("thinking_unknown",)), (True, ("thinking_unknown",)), (False, ())],
)
def test_unknown_thinking_is_noted(reasoning: bool | None, notes: tuple[str, ...]) -> None:
    record = structs.replace(RECORD, efforts=None, reasoning=reasoning)
    addition = build("gemini", record)
    assert "thinking" not in fields(addition)
    assert addition.notes == notes
    assert build("gemini", record, aistudio=DONOR).notes == ()


@pytest.mark.parametrize(
    "record",
    [
        structs.replace(RECORD, efforts=("low", "new", "high")),
        structs.replace(RECORD, unknown_options=("new",)),
    ],
)
def test_partial_thinking_keeps_known_levels_and_reports_the_gap(record: Record) -> None:
    addition = build("gemini", record)
    assert fields(addition)["thinking"] == {"levels": ["low", "high"], "zero_allowed": False}
    assert addition.notes == ("thinking_partial",)
    assert build("gemini", record, aistudio=DONOR).notes == ()
