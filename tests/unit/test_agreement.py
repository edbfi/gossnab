# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly comparison measures coverage without weakening its existing guarantees."""

import json

from scripts.agreement import report
from tests.support.catalogs import metadata, model, ultra_page


def test_replay_distinguishes_rejected_missing_and_untranslated_models() -> None:
    official = {
        "context_length": 1_000_000,
        "max_completion_tokens": 32_768,
        "thinking": {"levels": ["low", "medium", "high", "max"]},
    }
    claude = [
        official | {"id": "nova-7"},
        official | {"id": "claude-test", "native_capabilities": {"web_search": False}},
        {"id": "claude-missing", "created": 1796083200},
    ]
    feed = metadata(anthropic=[model("nova-7"), model("claude-test")])
    text, holds = report(json.dumps({"claude": claude, "devin": {}}).encode(), feed)
    assert holds
    assert "unexpected section or field shape" in text
    assert "`claude` | `3` | `2` | `1`" in text
    assert "`nova-7` | `admission` | `listed` | `id_pattern`" in text
    assert "`claude-missing` | `admission` | `listed` | `missing`" in text
    assert "zero_allowed" not in text
    assert "`claude-test` | `dynamic_allowed` | `False` | `True`" in text
    assert "`claude-test` | `web_search` | `False` | absent" in text
    claude[0]["context_length"] = 123
    assert not report(json.dumps({"claude": claude}).encode(), feed)[1]


def test_replay_uses_real_donors_and_checks_ultra_against_the_remaining_official_ids() -> None:
    name = "gemini-test"
    body = json.dumps(
        {
            "google-ultra": [{"id": name, "context_length": 123}, {"id": "gemini-official-1"}],
            "vertex": [
                {"id": name, "context_length": 456, "native_capabilities": {"web_search": True}}
            ],
        }
    ).encode()
    feed = metadata(google=[model(name)])
    unlisted, _ = report(body, feed, ultra_page())
    assert "not_confirmed" in unlisted
    unavailable, _ = report(body, feed, b"`gemini-test`")
    assert "Ultra page unavailable" in unavailable
    listed, _ = report(body, feed, ultra_page(name))
    assert "`context_length` | `123` | `456` | `vertex`" in listed
    assert "`google-ultra` | `web_search differs from vertex` | `gemini-test`" in listed


def test_unknown_fields_and_controls_are_reported_without_echoing_raw_payloads() -> None:
    body = json.dumps(
        {"codex-plus": [{"id": "demo", "extra": "arbitrary", "thinking": {"style": "arbitrary"}}]}
    ).encode()
    options = [{"type": "future|flag\n::error::"}, {"type": "effort", "values": ["high", "lower"]}]
    feed = metadata(anthropic=[model("claude-a", reasoning_options=options)])
    text, holds = report(body, feed)
    assert not holds  # No baseline comparison was possible.
    assert "extra" in text and "thinking.style" in text and "arbitrary" not in text
    assert "future" in text and "lower" in text
    assert "future|flag" not in text and "\n::error::" not in text


def test_search_evidence_requires_exact_ids_in_the_documented_list() -> None:
    docs = b"""---
title: Web search tool
featureMetadata:
  supportedModels:
    - nova-7
    - claude-demo
  supportedPlatforms:
    Claude API: stable
---
    - claude-other
"""
    feed = metadata(anthropic=[model("nova-7"), model("claude-demo-latest"), model("claude-other")])
    text, _ = report(b"{}", feed, search=docs)
    assert "`nova-7` | `no official entry`" in text
    assert "claude-demo" not in text and "claude-other" not in text
    assert "list unavailable" in report(b"{}", feed, search=docs.split(b"supportedPlatforms")[0])[0]
