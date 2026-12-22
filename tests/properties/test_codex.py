# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invariant 7 of 16.2 and the privacy of evidence, over generated passes."""

import json
from datetime import timedelta

import msgspec
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.unit.codex.samples import (
    NOW,
    added,
    answered,
    client,
    collect,
    failed,
    published,
    select,
    template,
)

from gossnab.catalog.client import check_client_catalog
from gossnab.catalog.sections import CODEX
from gossnab.codex.plans import section_for
from gossnab.codex.templates import Identifiers, official_templates
lazy from gossnab.codex.evidence import Evidence, Outcome

EMAIL = "someone@example.com"
# Few models, plans and accounts, so that tiers often agree, lose a model or fail in part.
SLUGS = ["gpt-a", "gpt-b"]
PLANS = ["plus", "pro", "free"]
CHANGES: list[dict[str, object]] = [
    {},
    {"visibility": "hide"},
    {"tool_mode": None},
    {"priority": 1},
    {"unknown": 1},
    {"description": f"By {EMAIL.upper()}"},
    {"unknown": [{EMAIL: 1}]},
]


def complete(plan: str, models: dict[str, dict[str, object]]) -> Outcome:
    return answered(plan, *(template(slug, **changes) for slug, changes in models.items()))


changes = st.just(CHANGES[0]) | st.sampled_from(CHANGES)
answers = st.dictionaries(st.sampled_from(SLUGS), changes)
plans = st.sampled_from(PLANS)
outcomes = st.builds(complete, plans, answers) | st.builds(failed, plans)
passes = st.lists(
    st.tuples(st.integers(1, 9), st.lists(outcomes, min_size=1, max_size=4)),
    min_size=1,
    max_size=4,
)
ids = st.just(set[str]()) | st.sets(st.sampled_from(SLUGS), max_size=1)


@settings(max_examples=300, deadline=None)
@given(passes, st.dictionaries(st.sampled_from(sorted(CODEX)), ids), ids)
def test_invariant_7_additions_are_confirmed_and_have_a_template(
    given_passes: list[tuple[int, list[Outcome]]], general: dict[str, set[str]], official: set[str]
) -> None:
    evidence: Evidence | None = None
    now = NOW
    today = client(*map(template, ["gpt-official", *sorted(official)]))
    for hours, accounts in given_passes:
        now += timedelta(hours=hours)
        evidence = collect(*accounts, previous=evidence, identifiers=Identifiers([EMAIL]), now=now)
        assert EMAIL not in msgspec.json.encode(evidence).decode().lower()

        selection = select(
            evidence,
            official=today,
            general={name: sorted(models) for name, models in general.items()},
            now=now,
        )
        merged = [*official_templates(today).values(), *published(selection)]
        check_client_catalog(json.dumps({"models": merged}).encode())
        slugs = {model["slug"] for model in merged}
        for section, models in added(selection).items():
            answers_of_tier = [
                account.answer
                for account in accounts
                if account.answer is not None and section_for(account.plan) == section
            ]
            for answer in answers_of_tier:
                assert set(models) <= answer.keys()
                assert all(t["visibility"] == "list" for slug in models for t in answer[slug])
            assert set(models) <= slugs - official
            assert not set(models) & general.get(section, set())
