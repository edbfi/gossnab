# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rebuilds recent official entries from models.dev and reports the differences."""

import asyncio
import os
import re
from datetime import UTC, datetime, time
from pathlib import Path
lazy from collections.abc import Mapping

import msgspec
from msgspec import Raw

from gossnab.additions.admission import admit
from gossnab.additions.entries import build_addition, fields, official_entries
from gossnab.additions.reasoning import KNOWN_EFFORTS
from gossnab.catalog.general import NESTED, Entry, NativeCapabilities, Thinking, split
from gossnab.catalog.sections import AUTOMATIC, DECODED, SECTIONS
from gossnab.config.settings import AutomaticSection
from gossnab.net.fetch import Download, FetchError, fetch, open_session
from gossnab.sources.models_dev import read_metadata
from gossnab.sources.table import GENERAL, METADATA, MIB, ULTRA_PAGE, Source
from gossnab.sources.ultra_page import read_ultra_page
lazy from gossnab.additions.entries import Official
lazy from gossnab.sources.models_dev import Provider

CLAUDE_SEARCH = Source(
    name="claude-search",
    url="https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool.md",
    interval=7 * 86400,
    deadline=25,
    max_bytes=MIB,
)
SINCE = datetime(2026, 6, 1, tzinfo=UTC).date()
GUARANTEED = {"claude": {"context_length", "max_completion_tokens", "levels"}}


async def download(source: Source) -> bytes:
    async with open_session() as session:
        result = await fetch(
            session, source.url, deadline=source.deadline, max_bytes=source.max_bytes
        )
    assert isinstance(result, Download)
    return result.body


def _cell(value: object) -> str:
    """Keep remote strings inside one Markdown cell and off their own CI log line."""
    if value is None:
        return "absent"
    text = ascii(str(value))[1:-1]
    return "`" + text.replace("`", r"\x60").replace("|", r"\x7c").replace("#", r"\x23") + "`"


def _row(*values: object) -> str:
    return "| " + " | ".join(map(_cell, values)) + " |"


def compared(entry: Entry) -> dict[str, object]:
    thinking = entry.thinking
    return {
        "context_length": entry.context_length or entry.inputTokenLimit,
        "max_completion_tokens": entry.max_completion_tokens or entry.outputTokenLimit,
        "levels": thinking and thinking.levels,
        "zero_allowed": bool(thinking and thinking.zero_allowed),
    }


def _baseline(official: Official, providers: Mapping[str, Provider]) -> tuple[list[str], bool]:
    """Keep the original comparison independent of donors and admission policy."""
    no_donors: dict[str, dict[str, Entry]] = {name: {} for name in SECTIONS}
    rows: list[str] = []
    recent = datetime.combine(SINCE, time(), UTC).timestamp()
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
                mark = " (should agree)" if guaranteed else ""
                rows.append(_row(name, record.id, field + mark, theirs, ours[field]))
    lines = [
        f"## {len(rows)} differences in {count} official entries released since {SINCE}",
        "",
        "Compared directly with models.dev, ignoring admission and donors.",
        "",
        "| Section | Model | Field | Official | From models.dev |",
        "|---|---|---|---|---|",
        *rows,
        *(_row(name, model, "entry", "listed", "missing") for name, model in sorted(missing)),
    ]
    # Without an entry to compare, silence would look like agreement.
    return lines, guaranteed_count > 0 and not broken


def _capabilities(entry: Entry) -> dict[str, object]:
    """CPA defaults thinking flags to false, while native capabilities are tri-state."""
    thinking = entry.thinking or Thinking()
    return {
        "context_length": entry.context_length or entry.inputTokenLimit,
        "max_completion_tokens": entry.max_completion_tokens or entry.outputTokenLimit,
        **fields(thinking),
        "zero_allowed": bool(thinking.zero_allowed),
        "dynamic_allowed": bool(thinking.dynamic_allowed),
        **fields(entry.native_capabilities or NativeCapabilities()),
        "supports_web_search": entry.supports_web_search,
        "supports_decisions": entry.supports_decisions,
        "supportedGenerationMethods": entry.supportedGenerationMethods,
        "supported_parameters": entry.supported_parameters,
        "supportedInputModalities": entry.supportedInputModalities,
        "supportedOutputModalities": entry.supportedOutputModalities,
    }


def _replay(
    official: Official, providers: Mapping[str, Provider], page: bytes | None, now: datetime
) -> list[str]:
    """Hide one official ID at a time, keeping aliases, competitors and other sections."""
    settings = AutomaticSection()
    recent = datetime.combine(settings.released_after, time(), UTC).timestamp()
    summary: list[str] = []
    rows: list[str] = []
    for name in sorted(AUTOMATIC):
        rules = SECTIONS[name].automatic
        assert rules is not None
        provider = providers.get(rules.provider)
        if provider is None:
            summary.append(_row(name, "provider unavailable", None, None))
            continue
        skipped = {s.id: s.released for s in provider.skipped}
        total = matched = added = 0
        for model, entry in official[name].items():
            record = provider.records.get(model)
            released = record.release_date if record else skipped.get(model)
            if (entry.created or 0) < recent and (
                released is None or released < settings.released_after
            ):
                continue
            total += 1
            if record is None:
                reason = "invalid_record" if model in skipped else "missing"
                rows.append(_row(name, model, "admission", "listed", reason, None))
                continue
            matched += 1
            others = official[name].keys() - {model}
            confirmed = None
            if rules.ultra:
                try:
                    confirmed = read_ultra_page(page or b"", others).ids
                except ValueError:
                    rows.append(
                        _row(name, model, "admission", "listed", "Ultra page unavailable", None)
                    )
                    continue
            result = admit(
                rules,
                provider.records.values(),
                skipped,
                official=others,
                settings=settings,
                confirmed=confirmed,
                now=now,
            )
            if record not in result.admitted:
                reason = next(r.reason for r in result.rejected if r.id == model)
                rows.append(_row(name, model, "admission", "listed", reason, None))
                continue
            added += 1
            addition = build_addition(name, record, official, origin="metadata")
            ours = _capabilities(msgspec.json.decode(addition.entry, type=Entry))
            for field, theirs in _capabilities(entry).items():
                if theirs != ours[field]:
                    rows.append(_row(name, model, field, theirs, ours[field], addition.donor))
        summary.append(_row(name, total, matched, added))
    return [
        "",
        "## Admission with one official ID hidden at a time (advisory)",
        "",
        f"Default rules with current data and donors, released or created since {settings.released_after}.",
        "",
        "| Section | Official | Valid metadata | Admitted |",
        "|---|---|---|---|",
        *summary,
        "",
        "| Section | Model | Field | Official | Replay | Donor |",
        "|---|---|---|---|---|---|",
        *rows,
    ]


def _drift(
    sections: Mapping[str, Raw], official: Official, providers: Mapping[str, Provider]
) -> list[str]:
    """Report unknown names, never the contents of arbitrary catalog fields."""
    rows: set[str] = set()
    for name in DECODED.intersection(sections):
        try:
            for entry in (
                msgspec.json.decode(sections[name], type=list[dict[str, Raw]] | None) or []
            ):
                for field in entry.keys() - Entry.__struct_fields__:
                    rows.add(_row(name, "unknown field", field))
                for key, shape in NESTED.items():
                    members = msgspec.json.decode(
                        entry.get(key, b"null"), type=dict[str, Raw] | None
                    )
                    for field in (members or {}).keys() - shape.__struct_fields__:
                        rows.add(_row(name, "unknown field", f"{key}.{field}"))
        except msgspec.DecodeError:
            rows.add(_row(name, "unexpected section or field shape", None))
    for name, provider in providers.items():
        for record in provider.records.values():
            for option in record.unknown_options:
                rows.add(_row(name, "unknown reasoning option", option))
            for effort in set(record.efforts or ()) - KNOWN_EFFORTS:
                rows.add(_row(name, "unknown effort", effort))
    for name in AUTOMATIC:
        for donor in SECTIONS[name].donors:
            for model in official[name].keys() & official[donor].keys():
                target = official[name][model].native_capabilities
                source = official[donor][model].native_capabilities
                if (target and target.web_search) != (source and source.web_search):
                    rows.add(_row(name, f"web_search differs from {donor}", model))
    return [
        "",
        "## Unmapped metadata and donor differences (advisory)",
        "",
        "| Section or provider | Finding | Name or model |",
        "|---|---|---|",
        *sorted(rows),
    ]


def _claude_search(
    official: Official, providers: Mapping[str, Provider], page: bytes | None
) -> list[str]:
    """Look only at the exact supportedModels list in the tool's front matter."""
    lines = [
        "",
        "## Claude API web search (advisory)",
        "",
        f"[Anthropic tool documentation]({CLAUDE_SEARCH.url})",
        "",
    ]
    parts = (page or b"").decode(errors="replace").split("\n---\n", 1)
    header = (
        parts[0] if len(parts) == 2 and parts[0].startswith("---\ntitle: Web search tool\n") else ""
    )
    match = re.search(
        r"^  supportedModels:\n((?:    - [a-zA-Z0-9._-]+\n)+)  supportedPlatforms:\n    Claude API: stable$",
        header,
        re.MULTILINE,
    )
    if not match:
        return [*lines, "Supported model list unavailable or changed."]
    supported = {line[6:] for line in match[1].splitlines()}
    claude = official["claude"]
    provider = providers.get("anthropic")
    candidates = set(provider.records) if provider else set[str]()
    rows: list[str] = []
    for model in sorted(supported & (claude.keys() | candidates)):
        entry = claude.get(model)
        native = entry and entry.native_capabilities
        if not native or native.web_search is not True:
            state = "no official entry" if entry is None else native and native.web_search
            rows.append(_row(model, state))
    return [
        *lines,
        f"{len(supported)} IDs listed. Exact matches without an official positive claim are shown below.",
        "",
        "| Documented model | Official native web search |",
        "|---|---|",
        *rows,
    ]


def report(
    general: bytes, metadata: bytes, page: bytes | None = None, search: bytes | None = None
) -> tuple[str, bool]:
    """Only the historical models.dev comparison determines the exit status."""
    now = datetime.now(UTC)
    sections = split(general)
    official = official_entries(sections)
    providers = read_metadata(None, metadata, None, now).providers
    lines, holds = _baseline(official, providers)
    lines.extend(_replay(official, providers, page, now))
    lines.extend(_drift(sections, official, providers))
    lines.extend(_claude_search(official, providers, search))
    return "\n".join(lines), holds


async def _optional(source: Source) -> bytes | None:
    try:
        return await download(source)
    except FetchError:
        return None


async def download_all() -> tuple[bytes, bytes, bytes | None, bytes | None]:
    return await asyncio.gather(
        download(GENERAL), download(METADATA), _optional(ULTRA_PAGE), _optional(CLAUDE_SEARCH)
    )


def main() -> int:
    text, holds = report(*asyncio.run(download_all()))
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as file:
            _ = file.write(f"{text}\n")
    return 0 if holds else 1


if __name__ == "__main__":
    raise SystemExit(main())
