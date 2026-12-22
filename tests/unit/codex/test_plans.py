# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from gossnab.codex.plans import section_for


@pytest.mark.parametrize(
    ("plan", "section"),
    [
        ("free", "codex-free"),
        ("plus", "codex-plus"),
        ("team", "codex-team"),
        ("business", "codex-team"),
        ("go", "codex-team"),
        ("pro", "codex-pro"),
        ("enterprise", "codex-pro"),
        ("free_workspace", "codex-pro"),
        ("\u00a0Team\n", "codex-team"),
    ],
)
def test_cdx_18_plans_map_to_sections_as_in_cpa(plan: str, section: str) -> None:
    assert section_for(plan) == section
