# SPDX-License-Identifier: AGPL-3.0-or-later
"""Selects the Codex additions of a build, and explains what was left out (8.4, 8.5)."""

from typing import Literal
lazy from collections.abc import Collection, Mapping
lazy from datetime import datetime

import msgspec
from msgspec import Raw, Struct

from gossnab.catalog.general import section_ids
from gossnab.catalog.sections import CODEX
from gossnab.codex.entries import build_entry
from gossnab.codex.evidence import live_tiers
from gossnab.codex.templates import Template, filter_template, is_complete, official_templates
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.codex.evidence import Evidence, Model
lazy from gossnab.config.settings import CodexSection

MOST_ADDITIONS = 10

type TemplateProblem = Literal["template_mismatch", "template_incomplete", "identifier_found"]


class CodexAddition(Struct, frozen=True, kw_only=True):
    id: str
    entry: Raw


class Withheld(Struct, frozen=True, kw_only=True):
    """A model that is in neither catalog because of its template."""

    # None for `identifier_found`, as even the slug could tell something (CDX-16).
    id: str | None
    reason: TemplateProblem


class CodexRejection(Struct, frozen=True, kw_only=True):
    """A confirmed model that is not added to one section."""

    section: str
    id: str
    reason: Literal["official", "official_template", "excluded", "limit"]


class CodexSelection(Struct, frozen=True, kw_only=True):
    # By section, then by ID.
    additions: Mapping[str, tuple[CodexAddition, ...]] = {}
    # In the order in which they follow the official ones.
    templates: tuple[Raw, ...] = ()
    withheld: tuple[Withheld, ...] = ()
    rejections: tuple[CodexRejection, ...] = ()
    # When the first tier with models expires (ARC-2).
    deadline: datetime | None = None


def select_codex(
    evidence: Evidence | None,
    general: Mapping[str, Raw],
    client: ClientSnapshot | None,
    *,
    sections: Mapping[str, CodexSection],
    manual: Mapping[str, Collection[str]],
    now: datetime,
) -> CodexSelection:
    """Select from stored evidence, judged by the current official documents.

    `evidence` is None while the module is inactive (CDX-19), and when a build is repeated because
    the merged client catalog was not valid (CDX-23). `manual` has the IDs that the operator added
    by section. They come first and need no template (MAN-4, CDX-21).
    """
    tiers = {name: tier for name, tier in live_tiers(evidence, now).items() if tier.models}
    if evidence is None or client is None:
        return CodexSelection()
    official = official_templates(client)
    rejections: list[CodexRejection] = []
    candidates: dict[str, list[str]] = {}
    # Models whose template is published for an official entry (CDX-22).
    listed: set[str] = set()
    for section in sorted(CODEX & tiers.keys()):
        official_ids = section_ids(general.get(section))
        exclude = sections[section].exclude
        candidates[section] = []
        for slug in sorted(tiers[section].models):
            if slug in official:
                reason = "official_template"
            elif slug in official_ids:
                reason = "official"
                if slug not in exclude:
                    listed.add(slug)
            elif slug in manual.get(section, ()):
                continue
            elif slug in exclude:
                reason = "excluded"
            else:
                candidates[section].append(slug)
                continue
            rejections.append(CodexRejection(section=section, id=slug, reason=reason))

    withheld = [Withheld(id=None, reason="identifier_found")] * evidence.identifier_found
    usable: dict[str, Template] = {}
    for slug in sorted(listed.union(*candidates.values())):
        result = _current_template(evidence.models.get(slug), official)
        if isinstance(result, dict):
            usable[slug] = result
        else:
            withheld.append(Withheld(id=slug, reason=result))

    additions: dict[str, tuple[CodexAddition, ...]] = {}
    for section, slugs in candidates.items():
        # A withheld model does not take the place of another one.
        sound = [slug for slug in slugs if slug in usable]
        additions[section] = tuple(
            CodexAddition(
                id=slug,
                entry=build_entry(section, usable[slug], evidence.models[slug].max_output_tokens),
            )
            for slug in sound[:MOST_ADDITIONS]
        )
        rejections += [
            CodexRejection(section=section, id=slug, reason="limit")
            for slug in sound[MOST_ADDITIONS:]
        ]

    added = {addition.id for some in additions.values() for addition in some}
    return CodexSelection(
        additions=additions,
        templates=tuple(
            Raw(msgspec.json.encode(usable[slug], order="deterministic"))
            for slug in sorted((listed | added) & usable.keys())
        ),
        withheld=tuple(withheld),
        rejections=tuple(rejections),
        deadline=min((tier.until for tier in tiers.values()), default=None),
    )


def _current_template(
    model: Model | None, official: Mapping[str, Template]
) -> Template | Literal["template_mismatch", "template_incomplete"]:
    """Apply the rules again with the official templates of today."""
    if model is None:
        return "template_incomplete"
    if model.template is None:
        return "template_mismatch"
    template = filter_template(model.template, official.values())
    return template if is_complete(template) else "template_incomplete"
