# SPDX-License-Identifier: AGPL-3.0-or-later
"""Derives an entry's reasoning settings from public metadata."""

from gossnab.catalog.general import Thinking
lazy from gossnab.catalog.sections import Section
lazy from gossnab.sources.models_dev import Record

LEVELS = frozenset({"minimal", "low", "medium", "high", "xhigh", "max"})
KNOWN_EFFORTS = LEVELS | {"none"}


def derive_thinking(section: Section, record: Record) -> Thinking | None:
    """Return the settings, or None if the record has none that can be used."""
    efforts = record.efforts or ()
    zero_allowed = record.toggle or "none" in efforts
    if not LEVELS.isdisjoint(efforts):
        kept = KNOWN_EFFORTS if section.level_none else LEVELS
        return Thinking(
            levels=[effort for effort in efforts if effort in kept],
            zero_allowed=zero_allowed,
            dynamic_allowed=section.dynamic_allowed,
        )
    if section.budgets and record.budget is not None:
        smallest, largest = record.budget
        return Thinking(min=smallest, max=largest, zero_allowed=zero_allowed)
    return None
