# SPDX-License-Identifier: AGPL-3.0-or-later
"""Maps subscription plans to sections, as CPA does (8.2)."""

from gossnab.catalog.strict_json import trim

SECTION_BY_PLAN = {
    "free": "codex-free",
    "plus": "codex-plus",
    "team": "codex-team",
    "business": "codex-team",
    "go": "codex-team",
}


def normalize_plan(plan: str) -> str:
    """Return the form in which plans are compared (CDX-18)."""
    return trim(plan).lower()


def section_for(plan: str) -> str:
    """Return the section CPA uses for a plan that is known."""
    return SECTION_BY_PLAN.get(normalize_plan(plan), "codex-pro")
