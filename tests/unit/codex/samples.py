# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic client templates, account answers and evidence."""

import copy
import json
from datetime import UTC, datetime
lazy from collections.abc import Mapping

import msgspec
from msgspec import Raw

from gossnab.catalog.client import ClientSnapshot
from gossnab.catalog.sections import CODEX
from gossnab.codex.evidence import Evidence, Outcome, read_answer, update_evidence
from gossnab.codex.selection import CodexSelection, select_codex
from gossnab.codex.templates import Identifiers
from gossnab.config.settings import CodexSection
lazy from gossnab.codex.templates import Template

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
NOBODY = Identifiers(())
TEMPLATE: Template = {
    "slug": "gpt-example",
    "display_name": "GPT Example",
    "description": "Synthetic",
    "base_instructions": "Be brief.",
    "minimal_client_version": "1.0.0",
    "visibility": "list",
    "default_reasoning_level": "low",
    "context_window": 1000,
    "max_context_window": 2000,
    "priority": 0,
    "supported_reasoning_levels": [
        {"effort": "low", "description": "Quick"},
        {"effort": "ultra", "description": "Thorough"},
    ],
    "available_in_plans": ["free", "plus", "pro", "team"],
    "apply_patch_tool_type": "freeform",
    "tool_mode": "direct",
    "shell_type": "shell_command",
    "supported_in_api": True,
    "support_verbosity": False,
    "supports_parallel_tool_calls": True,
    "truncation_policy": {"mode": "tokens", "limit": 10000},
    "experimental_supported_tools": ["clock"],
    "use_responses_lite": False,
    "supports_reasoning_effort_updates": True,
    "supports_search_tool": True,
    "input_modalities": ["text", "image"],
    "model_messages": {"instructions_template": "Hello", "approvals": None},
    "upgrade": None,
    "availability_nux": None,
}


def template(slug: str = "gpt-example", /, **changes: object) -> Template:
    return copy.deepcopy(TEMPLATE) | {"slug": slug} | changes


def without(name: str) -> Template:
    return {key: value for key, value in template().items() if key != name}


def client(*templates: Template) -> ClientSnapshot:
    """Return an official client catalog, by default with one model that nobody asks about."""
    models = templates or (template("gpt-official"),)
    return ClientSnapshot(document=Raw(json.dumps({"models": models}).encode()), etag=None)


def fields(document: bytes | Raw) -> dict[str, object]:
    return msgspec.json.decode(document, type=dict[str, object])


def relayed(body: str, status: int = 200) -> bytes:
    """Return what CPA answers when the service answered with this."""
    return json.dumps({"status_code": status, "header": {}, "body": body}).encode()


def answered(plan: str, *templates: Template | str) -> Outcome:
    """Return a complete account. A string stands for the usual template with that slug."""
    models = [template(given) if isinstance(given, str) else given for given in templates]
    return Outcome(plan=plan, answer=read_answer(relayed(json.dumps({"models": models}))))


def failed(plan: str) -> Outcome:
    return Outcome(plan=plan, answer=None)


def collect(
    *outcomes: Outcome,
    previous: Evidence | None = None,
    identifiers: Identifiers = NOBODY,
    official: ClientSnapshot | None = None,
    now: datetime = NOW,
) -> Evidence:
    """Return the evidence after one pass."""
    return update_evidence(
        previous, outcomes, identifiers=identifiers, client=official or client(), now=now
    )


def select(
    evidence: Evidence | None,
    *,
    official: ClientSnapshot | None = None,
    general: Mapping[str, list[str]] | None = None,
    exclude: Mapping[str, set[str]] | None = None,
    now: datetime = NOW,
) -> CodexSelection:
    """Build with these official IDs and exclusions by section."""
    listed = {
        name: Raw(json.dumps([{"id": model} for model in models]).encode())
        for name, models in (general or {}).items()
    }
    excluded = exclude or {}
    sections = {
        name: CodexSection(exclude=frozenset(excluded.get(name, frozenset()))) for name in CODEX
    }
    return select_codex(
        evidence, listed, official or client(), sections=sections, manual={}, now=now
    )


def added(selection: CodexSelection) -> dict[str, list[str]]:
    """Return the IDs of the additions by section, without empty sections."""
    return {
        name: [addition.id for addition in additions]
        for name, additions in selection.additions.items()
        if additions
    }


def published(selection: CodexSelection) -> list[Template]:
    return [fields(given) for given in selection.templates]


def slugs(selection: CodexSelection) -> list[object]:
    return [given["slug"] for given in published(selection)]
