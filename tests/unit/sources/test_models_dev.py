# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from datetime import UTC, date, datetime, timedelta

import msgspec
import pytest
from msgspec import structs

from gossnab.catalog.sections import PROVIDERS
from gossnab.sources.models_dev import MAX_MODELS, MetadataSnapshot, Record, read_metadata

NOW = datetime(2026, 12, 1, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
DEEP = b"[" * 100_000 + b"]" * 100_000


def model(model_id: str = "example-1", /, **changes: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "id": model_id,
        "name": "Example",
        "release_date": "2026-11-30",
        "limit": {"context": 2000, "output": 1000},
        "modalities": {"input": ["text", "image"], "output": ["text"]},
    }
    return fields | changes


def provider(*models: dict[str, object]) -> dict[str, object]:
    return {"models": {str(fields["id"]): fields for fields in models}}


def document(**changes: object) -> bytes:
    """Return a full document; None leaves a provider out."""
    providers: dict[str, object] = {name: provider(model()) for name in PROVIDERS}
    providers |= {name.replace("_", "-"): value for name, value in changes.items()}
    return json.dumps({name: value for name, value in providers.items() if value}).encode()


def raw_document(anthropic: bytes) -> bytes:
    """Return a document whose first provider has exactly these bytes as its models."""
    google = json.dumps(provider(model())).encode()
    return b'{"anthropic": {"models": %b}, "google": %b}' % (anthropic, google)


def read_one(**changes: object) -> Record:
    snapshot = read_metadata(None, document(google=provider(model(**changes))), None, NOW)
    return snapshot.providers["google"].records["example-1"]


def test_reads_only_the_needed_providers() -> None:
    body = b'{"other": {"models": [' + DEEP + b"]}, " + document()[1:]
    snapshot = read_metadata(None, body, '"a"', NOW)
    assert snapshot.providers.keys() == set(PROVIDERS)
    assert (snapshot.holds, snapshot.validator) == ({}, '"a"')


@pytest.mark.parametrize(
    "broken",
    [
        None,
        [],
        {"models": None},
        {"models": []},
        {"models": {}},
        {"name": "Google"},
        provider(model(name=1)),
        provider(*(model(f"example-{number}") for number in range(MAX_MODELS + 1))),
    ],
)
def test_holds_a_provider_until_it_recovers(broken: object) -> None:
    first = read_metadata(None, document(), '"a"', NOW)
    changed = document(google=broken, anthropic=provider(model("example-2")))
    held = read_metadata(first, changed, '"b"', NOW)
    assert held.providers["google"] == first.providers["google"]
    assert held.providers["anthropic"].records.keys() == {"example-2"}
    assert held.holds.keys() == {"google"}
    assert held.validator is None

    still_held = read_metadata(held, document(google=[]), '"c"', LATER)
    assert still_held.holds["google"].since == NOW
    assert read_metadata(still_held, document(), '"a"', LATER) == first


def test_a_provider_without_a_previous_copy_is_absent() -> None:
    snapshot = read_metadata(None, document(google_vertex=None), '"a"', NOW)
    assert snapshot.providers.keys() == set(PROVIDERS) - {"google-vertex"}
    assert snapshot.holds.keys() == {"google-vertex"}


@pytest.mark.parametrize("body", [b"", b"[]", b"{}", b'{"google": {"models": {}}}', DEEP])
def test_rejects_a_document_without_a_usable_provider(body: bytes) -> None:
    for previous in (None, read_metadata(None, document(), None, NOW)):
        with pytest.raises(ValueError):
            _ = read_metadata(previous, body, None, NOW)


@pytest.mark.parametrize(
    "changes",
    [
        {"id": ""},
        {"id": "x" * 201},
        {"id": " example-1"},
        {"name": " "},
        {"name": None},
        {"release_date": "2026-11"},
        {"release_date": "2026-02-30"},
        {"release_date": None},
        {"limit": {"context": 2000}},
        {"limit": {"context": 0, "output": 1000}},
        {"limit": {"context": 1000, "output": 1001}},
        {"limit": {"context": 2000, "output": 1000.5}},
        {"limit": {"context": True, "output": 1000}},
        {"limit": {"context": 2**63, "output": 1000}},
        {"modalities": {"input": ["text"]}},
        {"modalities": {"input": "text", "output": ["text"]}},
        {"modalities": {"input": ["text"] * 21, "output": ["text"]}},
        {"status": 1},
        {"type": 1},
        {"reasoning": "yes"},
        {"reasoning_options": {}},
        {"reasoning_options": [{"type": "effort"}]},
        {"reasoning_options": [{"type": "effort", "values": [1]}]},
        {"reasoning_options": [{"type": "budget_tokens", "min": "1", "max": 2}]},
    ],
)
def test_skips_only_the_invalid_record(changes: dict[str, object]) -> None:
    bad = model("bad") | changes
    google = read_metadata(
        None, document(google=provider(bad, model("good"))), None, NOW
    ).providers["google"]
    assert google.records.keys() == {"good"}
    [skipped] = google.skipped
    assert skipped.id == str(bad["id"])[:200]
    assert 0 < len(skipped.reason) <= 200


@pytest.mark.parametrize("bad", [DEEP, b"null", b'"\xff"'])
def test_survives_a_record_that_cannot_be_decoded(bad: bytes) -> None:
    good = json.dumps(model()).encode()
    body = raw_document(b'{"bad": %b, "example-1": %b}' % (bad, good))
    anthropic = read_metadata(None, body, None, NOW).providers["anthropic"]
    assert anthropic.records.keys() == {"example-1"}
    assert [skipped.id for skipped in anthropic.skipped] == ["bad"]


def test_invalid_records_do_not_count_towards_the_limit() -> None:
    full = provider(
        *(model(f"example-{number}") for number in range(MAX_MODELS)), model("bad", name=1)
    )
    google = read_metadata(None, document(google=full), None, NOW).providers["google"]
    assert len(google.records) == MAX_MODELS


def test_the_key_must_equal_the_id() -> None:
    models = {"other": model(), "example-2": model("example-2")}
    google = read_metadata(None, document(google={"models": models}), None, NOW).providers["google"]
    assert google.records.keys() == {"example-2"}
    assert [skipped.id for skipped in google.skipped] == ["other"]


def test_reads_every_field() -> None:
    options = [
        {"type": "new", "values": 1},
        {"type": "effort", "values": ["high", "low"], "extra": 1},
        {"type": "toggle"},
        {"type": "budget_tokens", "min": 0, "max": 500},
    ]
    record = read_one(
        type="chat", status="beta", reasoning=False, reasoning_options=options, cost={}
    )
    assert record == Record(
        id="example-1",
        name="Example",
        release_date=date(2026, 11, 30),
        context=2000,
        output=1000,
        input_modalities=("text", "image"),
        output_modalities=("text",),
        type="chat",
        status="beta",
        reasoning=False,
        unknown_options=("new",),
        efforts=("high", "low"),
        toggle=True,
        budget=(0, 500),
    )


@pytest.mark.parametrize(
    "bounds",
    [
        *({}, {"min": 1}, {"max": 1}, {"min": None, "max": 1}),
        *({"min": 5, "max": 1}, {"min": -1, "max": 1}),
    ],
)
def test_a_budget_needs_both_bounds(bounds: dict[str, object]) -> None:
    option = {"type": "budget_tokens"} | bounds
    assert read_one(reasoning_options=[option]) == read_one()


def test_an_older_extraction_has_no_validator() -> None:
    snapshot = read_metadata(None, document(), '"a"', NOW)
    older = structs.replace(snapshot, extraction=snapshot.extraction - 1)
    assert older.validator is None
    assert read_metadata(older, document(), '"a"', LATER) == snapshot


def test_the_last_of_duplicate_keys_counts() -> None:
    record = json.dumps(model()).encode()
    twice = b'{"example-1": 1, "example-1": {"name": 1, %b}' % record[1:]
    snapshot = read_metadata(None, raw_document(twice), None, NOW)
    assert snapshot.providers["anthropic"].records == {"example-1": read_one()}


def test_the_snapshot_survives_a_restart() -> None:
    first = read_metadata(
        None, document(google=provider(model(), model("bad", name=1))), '"a"', NOW
    )
    held = read_metadata(first, document(google=None), '"b"', LATER)
    assert msgspec.json.decode(msgspec.json.encode(held), type=MetadataSnapshot) == held
