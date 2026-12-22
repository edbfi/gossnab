# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic official documents."""

import json

from gossnab.catalog.sections import CONSUMED


def general(**sections: list[str]) -> bytes:
    """Return a catalog with two models in every section, except for the given ones."""
    ids = {name: ["model-a", "model-b"] for name in sorted(CONSUMED)} | sections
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
