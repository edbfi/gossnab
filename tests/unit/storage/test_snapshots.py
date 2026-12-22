# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from datetime import UTC, datetime
lazy from pathlib import Path

import pytest
from msgspec import Raw
from tests.unit.codex.samples import answered, collect

from gossnab.catalog.client import ClientSnapshot
from gossnab.catalog.holds import GeneralSnapshot, Hold
from gossnab.storage.snapshots import (
    load_client,
    load_codex,
    load_general,
    load_metadata,
    save_client,
    save_codex,
    save_general,
)

GENERAL = "official-general.json"
CLIENT = "official-client.json"
METADATA = "metadata.json"

HOLD = Hold(
    reason="lost ü", since=datetime(2026, 12, 1, 1, 2, 3, 456789, tzinfo=UTC), invalid=False
)
# Most consumed sections are missing, which OFF-4 would refuse in a first document.
SNAPSHOT = GeneralSnapshot(
    sections={
        "unknown": Raw(b'{ "big": 12345678901234567890123, "float": 1.0e0 }'),
        "claude": Raw('[ {"id":\t"claude-example", "x": "\\u00fc ü \\/"} ]'.encode()),
        "gemini": Raw(b"[]"),
    },
    holds={"gemini": HOLD},
    etag='W/"a"',
)
TEMPLATE = {
    "slug": "gpt-example",
    "display_name": "GPT Example ü",
    "description": "Synthetic",
    "base_instructions": "Be brief.\n",
    "minimal_client_version": "1.0.0",
    "visibility": "list",
    "default_reasoning_level": "low",
    "context_window": 100,
    "max_context_window": 100,
    "priority": 0,
    "supported_reasoning_levels": [{"effort": "low"}],
}
DOCUMENT = f"\n {json.dumps({'models': [TEMPLATE]}, indent=2, ensure_ascii=False)}\r\n".encode()


def general_file(sections: str = "{}", *, version: str = "1", since: str = "") -> bytes:
    hold = f'"gemini": {{"reason": "r", "since": "{since}", "invalid": true}}' if since else ""
    snapshot = f'{{"sections": {sections}, "holds": {{{hold}}}, "etag": null}}'
    return f'{{"format": {version}, "snapshot": {snapshot}}}'.encode()


def client_file(document: str, version: int = 1) -> bytes:
    return json.dumps({"format": version, "document": document, "etag": None}).encode()


def test_sto_7_nothing_is_stored_yet(tmp_path: Path) -> None:
    assert load_general(tmp_path) is None
    assert load_client(tmp_path) is None
    assert not list(tmp_path.iterdir())


def test_off_5_off_7_off_8_the_general_snapshot_survives_exactly(tmp_path: Path) -> None:
    save_general(tmp_path, SNAPSHOT)
    loaded = load_general(tmp_path)
    assert loaded is not None
    assert loaded == SNAPSHOT
    assert list(loaded.sections) == list(SNAPSHOT.sections)


@pytest.mark.parametrize("etag", ['"a"', None])
def test_src_3_the_client_document_survives_exactly(tmp_path: Path, etag: str | None) -> None:
    save_client(tmp_path, ClientSnapshot(document=Raw(DOCUMENT), etag=etag))
    loaded = load_client(tmp_path)
    assert loaded is not None
    assert bytes(loaded.document) == DOCUMENT
    assert loaded.etag == etag


def test_sto_2_reads_format_1(tmp_path: Path) -> None:
    """Files of earlier releases must stay readable, so these literals must not change."""
    _ = (tmp_path / GENERAL).write_bytes(general_file(since="2026-12-01T00:00:00Z"))
    _ = (tmp_path / CLIENT).write_bytes(client_file(DOCUMENT.decode()))
    general = load_general(tmp_path)
    assert general is not None
    assert general.holds["gemini"].since == datetime(2026, 12, 1, tzinfo=UTC)
    assert load_client(tmp_path) is not None


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00" * 64,
        general_file()[:-1],
        pytest.param(
            general_file('{"unknown": ?}').replace(b"?", b"[" * 1_000_000), id="nested too deeply"
        ),
        b"{}",
        general_file(version="2"),
        general_file(version="null"),
        general_file("[]"),
        general_file(since="2026-12-01T00:00:00"),
        general_file('{"claude": [null]}'),
        general_file('{"Claude": [null]}'),
        general_file('{"claude": [{"id": "a", "id": "b"}]}'),
        general_file("{}").replace(b'"etag": ', b'"etag": "\\r\\nx", "x": '),
        general_file('{"claude": [{"id": "a"}, {"id": "a "}]}'),
        general_file('{"unknown": "?"}').replace(b"?", b"\xff"),
    ],
)
def test_sto_2_a_corrupt_general_file_is_set_aside(data: bytes, tmp_path: Path) -> None:
    _ = (tmp_path / f"{GENERAL}.corrupt").write_bytes(b"older")
    _ = (tmp_path / GENERAL).write_bytes(data)
    assert load_general(tmp_path) is None
    assert [path.name for path in tmp_path.iterdir()] == [f"{GENERAL}.corrupt"]
    assert (tmp_path / f"{GENERAL}.corrupt").read_bytes() == data


@pytest.mark.parametrize(
    "data",
    [b"", client_file(DOCUMENT.decode(), 2), client_file('{"models": []}'), client_file("{")],
)
def test_sto_2_a_corrupt_client_file_is_set_aside(data: bytes, tmp_path: Path) -> None:
    _ = (tmp_path / CLIENT).write_bytes(data)
    assert load_client(tmp_path) is None
    assert (tmp_path / f"{CLIENT}.corrupt").read_bytes() == data
    assert not (tmp_path / CLIENT).exists()


def test_sto_2_a_file_that_cannot_be_set_aside_counts_as_absent(tmp_path: Path) -> None:
    (tmp_path / f"{GENERAL}.corrupt").mkdir()
    _ = (tmp_path / GENERAL).write_bytes(b"")
    assert load_general(tmp_path) is None


RECORD = (
    '{"id":"a","name":"A","release_date":"2026-12-01","context":10,"output":5,'
    '"input_modalities":["text"],"output_modalities":["text"]}'
)


@pytest.mark.parametrize(
    ("provider", "record", "usable"),
    [
        ("google", RECORD, True),
        ("elsewhere", RECORD, False),
        ("google", RECORD.replace('"a"', '"b"'), False),
        ("google", RECORD.replace('"A"', '""'), False),
        ("google", RECORD.replace("10", "4"), False),
    ],
)
def test_sto_2_stored_metadata_is_checked(
    provider: str, record: str, usable: bool, tmp_path: Path
) -> None:
    providers = f'{{"{provider}": {{"records": {{"a": {record}}}, "skipped": []}}}}'
    snapshot = f'{{"providers": {providers}, "holds": {{}}, "extraction": 1, "etag": null}}'
    _ = (tmp_path / METADATA).write_text(f'{{"format": 1, "snapshot": {snapshot}}}')
    assert (load_metadata(tmp_path) is not None) == usable


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"completed":"2026', '"completed":"9999'),
        ("codex-plus", "codex-other"),
        ('"slug":"gpt-example"', '"slug":"gpt-other"'),
        ('"max_output_tokens":null', '"max_output_tokens":-5'),
        ('"models":["gpt-example"]', '"models":["gpt-missing"]'),
        ('"models":["gpt-example"]', '"models":["gpt-example","gpt-example"]'),
        ('"disagreed":{}', '"disagreed":{"a b":"2026-12-22T12:00:00Z"}'),
        ('"disagreed":{}', '"disagreed":{"gpt-example":"2026-12-22T12:00:00Z"}'),
        ('"context_window":1000', '"context_window":0'),
    ],
)
def test_sto_2_stored_evidence_is_checked(old: str, new: str, tmp_path: Path) -> None:
    save_codex(tmp_path, collect(answered("plus", "gpt-example")))
    assert load_codex(tmp_path) is not None
    file = tmp_path / "codex.json"
    text = file.read_text()
    assert old in text
    _ = file.write_text(text.replace(old, new))
    assert load_codex(tmp_path) is None
    assert not file.exists()
