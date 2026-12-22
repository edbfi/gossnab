# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns the answers of connected accounts into evidence for each tier."""

import re
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Annotated, override
lazy from collections.abc import Collection, Iterable, Mapping

import msgspec
from msgspec import Meta, Struct, structs

from gossnab.catalog.sections import CODEX
from gossnab.codex.json_types import is_list, is_object
from gossnab.codex.plans import normalize_plan, section_for
from gossnab.codex.templates import (
    Template,
    agreed_template,
    is_acceptable,
    official_templates,
)
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.codex.templates import Identifiers

LIFETIME = timedelta(hours=24)
SLUG = re.compile(r"[a-z0-9]+([._-][a-z0-9]+)*")
RESTRICTIONS = (
    "allow_only_codex_cloud_agent_orchestrator",
    "allow_only_chatgpt_workspace_executor",
)


class Outcome(Struct, frozen=True, kw_only=True):
    """What asking one account gave."""

    plan: str
    # By slug. None if the account is incomplete.
    answer: Mapping[str, tuple[Template, ...]] | None
    # Whether it was not even asked, because CPA does not use the account for now.
    paused: bool = False

    @override
    def __repr__(self) -> str:
        # The answer could contain an identifier.
        return f"Outcome(plan={self.plan!r}, complete={self.answer is not None})"


class Tier(Struct, frozen=True, kw_only=True):
    # The slugs that every complete account confirmed, sorted.
    models: tuple[str, ...]
    # When all accounts, except those that CPA had paused, were last complete in one pass.
    completed: Annotated[datetime, Meta(tz=True)]

    @property
    def until(self) -> datetime:
        return self.completed + LIFETIME


class Model(Struct, frozen=True, kw_only=True):
    """What the newest pass that returned the model said about it."""

    # Filtered by the official templates of that time. None if the accounts disagreed.
    template: Template | None
    max_output_tokens: int | None


class Evidence(Struct, frozen=True, kw_only=True):
    """Everything that is stored about accounts. It names none of them."""

    # By section, only for those with accounts.
    tiers: Mapping[str, Tier]
    # By slug, for every model of a tier.
    models: Mapping[str, Model]
    # When accounts last returned different templates, by slug.
    disagreed: Mapping[str, Annotated[datetime, Meta(tz=True)]]
    # Whether a pass since the last complete one withheld a model that contained an identifier.
    identifier_found: bool
    # When accounts were last asked, whatever came of it. Set before the first request.
    asked: Annotated[datetime, Meta(tz=True)] | None = None


NOTHING = Evidence(tiers={}, models={}, disagreed={}, identifier_found=False)


class _Relayed(Struct, frozen=True, kw_only=True):
    status_code: int
    body: str


def read_answer(data: bytes) -> dict[str, tuple[Template, ...]]:
    """Read what CPA relayed, itself with status 200, for an `Outcome`.

    ValueError means that the account is incomplete. It never quotes the answer.
    """
    status, models = 200, None
    with suppress(ValueError, RecursionError):
        relayed = msgspec.json.decode(data, type=_Relayed)
        status = relayed.status_code
        if status == 200:
            models = msgspec.json.decode(relayed.body, type=dict[str, object]).get("models")
    if status != 200:
        raise ValueError(f"the service answered with status {status}")
    if not is_list(models):
        raise ValueError("the answer is not a list of models")
    answer: dict[str, tuple[Template, ...]] = {}
    for model in filter(is_object, models):
        slug = model.get("slug")
        if isinstance(slug, str):
            answer[slug] = (*answer.get(slug, ()), model)
    return answer


def update_evidence(
    previous: Evidence | None,
    outcomes: Collection[Outcome],
    *,
    identifiers: Identifiers,
    client: ClientSnapshot,
    now: datetime,
) -> Evidence:
    """Return the evidence after a pass, given one outcome for each account in the listing.

    If the listing itself failed, the previous evidence simply stays.
    """
    official = official_templates(client)
    old_tiers = live_tiers(previous, now)
    tiers: dict[str, Tier] = {}
    for section in sorted(CODEX):
        members = [outcome for outcome in outcomes if section_for(outcome.plan) == section]
        confirmed = [
            _confirmed(outcome.answer, normalize_plan(outcome.plan), official)
            for outcome in members
            if outcome.answer is not None
        ]
        if members and len(confirmed) == len(members):
            by_all = set[str].intersection(*confirmed)
            tiers[section] = Tier(models=tuple(sorted(by_all)), completed=now)
        elif members and (old := old_tiers.get(section)):
            kept = tuple(slug for slug in old.models if all(slug in c for c in confirmed))
            # Accounts that CPA does not use must not end what the others still confirm.
            others_agree = bool(confirmed) and all(
                outcome.paused for outcome in members if outcome.answer is None
            )
            # Never later than now, or a clock that ran ahead would lengthen the 24 hours.
            completed = now if others_agree else min(old.completed, now)
            tiers[section] = Tier(models=kept, completed=completed)

    everyone = all(outcome.answer is not None for outcome in outcomes)
    silent = {section_for(outcome.plan) for outcome in outcomes if outcome.answer is None}
    disagreed = {} if previous is None else _recent(previous.disagreed, now)
    models: dict[str, Model] = {}
    revealing: set[str] = set()
    # Also models that no tier has yet: accounts may disagree before one is confirmed.
    returned = {slug for outcome in outcomes for slug in outcome.answer or ()}
    kept = {slug for tier in tiers.values() for slug in tier.models}
    for slug in sorted(kept | disagreed.keys() | returned - official.keys()):
        if not SLUG.fullmatch(slug):
            continue
        given = [t for o in outcomes if o.answer is not None for t in o.answer.get(slug, ())]
        old = None if previous is None else previous.models.get(slug)
        having = {section for section, tier in tiers.items() if slug in tier.models}
        agreed = agreed_template(given, official.values())
        if given and agreed is None:
            disagreed[slug] = now
        elif given and everyone:
            _ = disagreed.pop(slug, None)
        if slug in disagreed:
            model = Model(template=None, max_output_tokens=None)
        elif old is not None and (not given or silent & having):
            # Whoever did not answer may disagree, so what all had agreed on stays.
            model = old
        elif given:
            model = Model(template=agreed, max_output_tokens=_agreed_limit(given))
        else:
            continue
        # A kept template is searched again, because there may be new credentials.
        if not having:
            continue
        if identifiers.occur_in([slug, given, model.template]):
            revealing.add(slug)
        else:
            models[slug] = model
    return Evidence(
        tiers={
            section: Tier(
                models=tuple(slug for slug in tier.models if slug in models),
                completed=tier.completed,
            )
            for section, tier in tiers.items()
        },
        models=models,
        # The difference itself is remembered, but no name that tells something about an account.
        disagreed={s: seen for s, seen in disagreed.items() if not identifiers.occur_in(s)},
        # The model has left its tier, so an incomplete pass may not find the identifier again.
        identifier_found=bool(revealing)
        or (previous is not None and previous.identifier_found and not everyone),
        asked=previous and previous.asked,
    )


def _recent(times: Mapping[str, datetime], now: datetime) -> dict[str, datetime]:
    """Return the times of the last 24 hours, none of them later than now."""
    return {name: min(time, now) for name, time in times.items() if now - time < LIFETIME}


def check_evidence(evidence: Evidence) -> None:
    """Raise ValueError for stored evidence that this module would not have made."""
    if not evidence.tiers.keys() <= CODEX:
        raise ValueError("unknown section")
    for tier in evidence.tiers.values():
        known = evidence.models.keys() >= {*tier.models}
        unique = len({*tier.models}) == len(tier.models)
        if not known or not unique or tier.completed.year >= datetime.max.year:
            raise ValueError("a tier is invalid")
    if not all(SLUG.fullmatch(slug) for slug in evidence.disagreed):
        raise ValueError("a slug is invalid")
    for slug, model in evidence.models.items():
        limit, template = model.max_output_tokens, model.template
        if not SLUG.fullmatch(slug) or (limit is not None and not 0 < limit < 2**63):
            raise ValueError("a model is invalid")
        if template is None:
            continue
        if (
            slug in evidence.disagreed
            or template.get("slug") != slug
            or not is_acceptable(template)
        ):
            raise ValueError("a template is invalid")


def without_future(evidence: Evidence, now: datetime) -> Evidence:
    """Return stored evidence without times after now, which would lengthen the 24 hours."""
    return structs.replace(
        evidence,
        tiers={
            section: structs.replace(tier, completed=min(tier.completed, now))
            for section, tier in evidence.tiers.items()
        },
        disagreed=_recent(evidence.disagreed, now),
        asked=evidence.asked if evidence.asked is not None and evidence.asked <= now else None,
    )


def live_tiers(evidence: Evidence | None, now: datetime) -> dict[str, Tier]:
    """Return the tiers whose evidence has not expired."""
    if evidence is None:
        return {}
    return {section: tier for section, tier in evidence.tiers.items() if now < tier.until}


def _confirmed(
    answer: Mapping[str, tuple[Template, ...]], plan: str, official: Collection[str]
) -> set[str]:
    """Return the slugs that this account confirms."""
    return {
        slug
        for slug, templates in answer.items()
        if SLUG.fullmatch(slug)
        and slug not in official
        and all(_is_available(template, plan) for template in templates)
    }


def _is_available(template: Template, plan: str) -> bool:
    plans = template.get("available_in_plans")
    names = (
        [normalize_plan(name) for name in plans if isinstance(name, str)] if is_list(plans) else []
    )
    return (
        template.get("visibility") == "list"
        and plan in names
        # Anything but false or nothing counts as a restriction.
        and not any(template.get(name) for name in RESTRICTIONS)
        and is_acceptable(template)
    )


def _agreed_limit(templates: Iterable[Template]) -> int | None:
    """Return the output limit, if it is valid and all that were returned are equal."""
    limits: set[int] = set()
    for template in templates:
        limit, context = template.get("max_output_tokens"), template.get("context_window")
        if limit is None:
            continue
        if type(limit) is not int or isinstance(context, bool):
            return None
        if not isinstance(context, (int, float)) or not 0 < limit <= context:
            return None
        limits.add(limit)
    return limits.pop() if len(limits) == 1 else None
