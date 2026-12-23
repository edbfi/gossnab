# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds the models that the operator added by hand."""

from typing import Literal
lazy from collections.abc import Collection, Mapping

from msgspec import structs

from gossnab.additions.admission import is_valid
from gossnab.additions.entries import Addition, build_addition, encode, fields, outline
from gossnab.catalog.general import NativeCapabilities
from gossnab.catalog.sections import SECTIONS
lazy from gossnab.additions.entries import Official
lazy from gossnab.config.settings import ManualEntry, ManualModel
lazy from gossnab.sources.models_dev import Record

type ManualProblem = Literal["official", "official_empty", "not_found", "invalid_record"]


def build_manual(
    model: ManualModel,
    official: Official,
    records: Mapping[str, Mapping[str, Record]],
    skipped: Mapping[str, Collection[str]],
) -> Addition | ManualProblem:
    """Return the addition, or why there is none. `records` and `skipped` are by provider."""
    entries = official[model.section]
    if model.id in entries:
        return "official"
    automatic = SECTIONS[model.section].automatic
    if automatic is not None and automatic.ultra and not entries:
        return "official_empty"
    if model.entry is not None:
        return _described(model.section, model.id, model.entry)
    provider = model.provider or ""
    record = records.get(provider, {}).get(model.id)
    if record is None:
        return "invalid_record" if model.id in skipped.get(provider, ()) else "not_found"
    if not is_valid(record):
        return "invalid_record"
    capabilities = None
    if model.web_search is not None:
        capabilities = NativeCapabilities(web_search=model.web_search)
    return build_addition(
        model.section, record, official, origin="manual", native_capabilities=capabilities
    )


def _described(section: str, model: str, entry: ManualEntry) -> Addition:
    defaults = outline(section, model, model if entry.display_name is None else entry.display_name)
    given = {name: value for name, value in fields(entry).items() if value is not None}
    return Addition(id=model, entry=encode(structs.replace(defaults, **given)), origin="manual")
