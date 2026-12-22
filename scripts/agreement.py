# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rebuilds recent official entries from models.dev and reports the differences."""

import asyncio
import os
from datetime import UTC, datetime, time
from pathlib import Path

import msgspec

from gossnab.additions.entries import build_addition, official_entries
from gossnab.catalog.general import Entry, split
from gossnab.catalog.sections import AUTOMATIC, SECTIONS
from gossnab.net.fetch import Download, fetch, open_session
from gossnab.sources.models_dev import read_metadata
from gossnab.sources.table import GENERAL, METADATA, Source

# Section 7.1 states that these agreed for every `claude` entry released since then.
SINCE = datetime(2026, 6, 1, tzinfo=UTC).date()
GUARANTEED = {"claude": {"context_length", "max_completion_tokens", "levels"}}


async def download(source: Source) -> bytes:
    async with open_session() as session:
        result = await fetch(
            session, source.url, deadline=source.deadline, max_bytes=source.max_bytes
        )
    assert isinstance(result, Download)
    return result.body


def compared(entry: Entry) -> dict[str, object]:
    thinking = entry.thinking
    return {
        "context_length": entry.context_length or entry.inputTokenLimit,
        "max_completion_tokens": entry.max_completion_tokens or entry.outputTokenLimit,
        "levels": thinking and thinking.levels,
        "zero_allowed": bool(thinking and thinking.zero_allowed),
    }


def report(general: bytes, metadata: bytes) -> tuple[str, bool]:
    """Return the differences as Markdown, and whether the results of 7.1 still hold."""
    official = official_entries(split(general))
    providers = read_metadata(None, metadata, None, datetime.now(UTC)).providers
    no_donors: dict[str, dict[str, Entry]] = {name: {} for name in SECTIONS}
    rows: list[str] = []
    recent = datetime.combine(SINCE, time(), UTC).timestamp()
    # Such a model says nothing about the mapping, but Gossnab could not have added it.
    missing = {
        (name, model)
        for name in GUARANTEED
        for model, entry in official[name].items()
        if (entry.created or 0) >= recent
    }
    broken = False
    count = guaranteed_count = 0
    for name in sorted(AUTOMATIC):
        rules = SECTIONS[name].automatic
        assert rules is not None
        provider = providers.get(rules.provider)
        for record in provider.records.values() if provider else ():
            entry = official[name].get(record.id)
            if entry is not None:
                missing.discard((name, record.id))
            if entry is None or record.release_date < SINCE:
                continue
            count += 1
            guaranteed_count += name in GUARANTEED
            rebuilt = build_addition(name, record, no_donors, origin="metadata").entry
            ours = compared(msgspec.json.decode(rebuilt, type=Entry))
            for field, theirs in compared(entry).items():
                if ours[field] == theirs:
                    continue
                guaranteed = field in GUARANTEED.get(name, set())
                broken = broken or guaranteed
                mark = " **(should agree)**" if guaranteed else ""
                rows.append(f"| {name} | {record.id} | {field}{mark} | {theirs} | {ours[field]} |")
    lines = [
        f"## {len(rows)} differences in {count} official entries released since {SINCE}",
        "",
        "| Section | Model | Field | Official | From models.dev |",
        "|---|---|---|---|---|",
        *rows,
        *(f"| {name} | {model} | entry | listed | missing |" for name, model in sorted(missing)),
    ]
    # Without an entry to compare, silence would look like agreement.
    return "\n".join(lines), guaranteed_count > 0 and not broken


async def download_both() -> tuple[bytes, bytes]:
    return await asyncio.gather(download(GENERAL), download(METADATA))


def main() -> int:
    text, holds = report(*asyncio.run(download_both()))
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as file:
            _ = file.write(f"{text}\n")
    return 0 if holds else 1


if __name__ == "__main__":
    raise SystemExit(main())
