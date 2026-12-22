# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic official documents."""

import json

from gossnab.catalog.sections import CONSUMED, PROVIDERS


def general(**sections: list[str]) -> bytes:
    """Return a catalog with two models in every section, except for the given ones."""
    given = {name.replace("_", "-"): entries for name, entries in sections.items()}
    ids = {name: ["model-a", "model-b"] for name in sorted(CONSUMED)}
    ids |= {"google-ultra": ["gemini-official-1"]} | given
    return json.dumps(
        {name: [{"id": i} for i in entries] for name, entries in ids.items()}
    ).encode()


def client(slug: str = "model-a") -> bytes:
    template = {
        "slug": slug,
        "display_name": "Model",
        "description": "A model",
        "base_instructions": "Be brief.",
        "minimal_client_version": "0.1.0",
        "visibility": "list",
        "default_reasoning_level": "low",
        "supported_reasoning_levels": [{"effort": "low"}],
        "context_window": 1000,
        "max_context_window": 1000,
        "priority": 0,
    }
    return json.dumps({"models": [template]}).encode()


def metadata(**providers: list[dict[str, object]]) -> bytes:
    """Return models.dev's document. Every provider has one old model besides the given ones."""
    names = {name: name.replace("_", "-") for name in providers}
    wanted = {names[name]: models for name, models in providers.items()}
    return json.dumps(
        {
            name: {
                "models": {
                    str(m["id"]): m for m in [model("old", "2020-01-01"), *wanted.get(name, [])]
                }
            }
            for name in PROVIDERS
        }
    ).encode()


def model(name: str, released: str = "2026-11-20", **changes: object) -> dict[str, object]:
    """Return one model as models.dev writes it."""
    return {
        "id": name,
        "name": name.title(),
        "release_date": released,
        "limit": {"context": 1_000_000, "output": 32_768},
        "modalities": {"input": ["text", "image"], "output": ["text"]},
        "reasoning": True,
        "reasoning_options": [{"type": "effort", "values": ["low", "medium", "high", "max"]}],
    } | changes


def ultra_page(*ids: str) -> bytes:
    """Return Google's page, which always names one official model."""
    return "\n".join(f"| Model | `{name}` |" for name in ("gemini-official-1", *ids)).encode()
