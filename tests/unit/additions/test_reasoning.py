# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from msgspec import structs
from tests.unit.additions.records import RECORD

from gossnab.additions.reasoning import derive_thinking
from gossnab.catalog.general import Thinking
from gossnab.catalog.sections import SECTIONS

BUDGET = (1024, 64_000)


@pytest.mark.parametrize(
    ("section", "efforts", "toggle", "budget", "expected"),
    [
        # THK-1 to THK-3
        (
            "claude",
            ("low", "ultra", "max"),
            False,
            BUDGET,
            Thinking(levels=["low", "max"], zero_allowed=False, dynamic_allowed=True),
        ),
        (
            "claude",
            ("low",),
            True,
            None,
            Thinking(levels=["low"], zero_allowed=True, dynamic_allowed=True),
        ),
        ("gemini", ("none", "high"), False, None, Thinking(levels=["high"], zero_allowed=True)),
        (
            "copilot",
            ("none", "high"),
            False,
            None,
            Thinking(levels=["none", "high"], zero_allowed=True),
        ),
        # THK-4
        ("claude", None, True, BUDGET, Thinking(min=1024, max=64_000, zero_allowed=True)),
        ("copilot", ("ultra",), False, BUDGET, Thinking(min=1024, max=64_000, zero_allowed=False)),
        ("copilot", ("none",), False, BUDGET, Thinking(min=1024, max=64_000, zero_allowed=True)),
        # THK-5
        ("claude", None, True, None, None),
        ("copilot", ("none",), False, None, None),
        # THK-6
        ("vertex", ("low",), False, BUDGET, Thinking(levels=["low"], zero_allowed=False)),
        ("google-ultra", None, True, BUDGET, None),
    ],
)
def test_thk_1_to_6(
    section: str,
    efforts: tuple[str, ...] | None,
    toggle: bool,
    budget: tuple[int, int] | None,
    expected: Thinking | None,
) -> None:
    record = structs.replace(RECORD, efforts=efforts, toggle=toggle, budget=budget)
    assert derive_thinking(SECTIONS[section], record) == expected
