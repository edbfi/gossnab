# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns models.dev's catalog into checked records (6.4)."""

from typing import Annotated
lazy import datetime
lazy from collections.abc import Mapping

import msgspec
from msgspec import Meta, Raw, Struct

from gossnab.catalog.sections import PROVIDERS

# Raise this when the same document would give other records (MET-6).
EXTRACTION_VERSION = 1
# Far more than any provider has. It bounds what /status can list.
MAX_MODELS = 500
LONGEST_TEXT = 200

type Text = Annotated[str, Meta(pattern=r"\S", max_length=LONGEST_TEXT)]
type Words = Annotated[tuple[Annotated[str, Meta(max_length=50)], ...], Meta(max_length=20)]
type Limit = Annotated[int, Meta(gt=0, le=2**63 - 1)]
type Budget = Annotated[int, Meta(ge=-(2**63), le=2**63 - 1)]


class Record(Struct, frozen=True, kw_only=True):
    """What Gossnab uses of one model (MET-5)."""

    id: str
    name: str
    release_date: datetime.date
    context: int
    output: int
    input_modalities: tuple[str, ...]
    output_modalities: tuple[str, ...]
    status: str | None = None
    reasoning: bool | None = None
    # From the option of type "effort", in its order; None if there is no such option.
    efforts: tuple[str, ...] | None = None
    toggle: bool = False
    # The smallest and largest thinking budget.
    budget: tuple[int, int] | None = None


class Skipped(Struct, frozen=True, kw_only=True):
    """A model whose record is invalid."""

    id: str
    reason: str


class Provider(Struct, frozen=True, kw_only=True):
    """The models of one provider, by ID."""

    records: Mapping[str, Record]
    skipped: tuple[Skipped, ...]


class ProviderHold(Struct, frozen=True, kw_only=True):
    """Why a provider keeps its previous copy, if it has one, and since when."""

    reason: str
    since: Annotated[datetime.datetime, Meta(tz=True)]


class MetadataSnapshot(Struct, frozen=True, kw_only=True):
    """Everything kept from models.dev, stored as one file."""

    # A held provider without a previous copy is missing here.
    providers: Mapping[str, Provider]
    holds: Mapping[str, ProviderHold]
    extraction: int
    etag: str | None

    @property
    def validator(self) -> str | None:
        """The ETag to send. A 304 would keep held or differently extracted data (OFF-6, MET-6)."""
        return None if self.holds or self.extraction != EXTRACTION_VERSION else self.etag


class Limits(Struct, frozen=True, kw_only=True):
    context: Limit
    output: Limit


class Modalities(Struct, frozen=True, kw_only=True):
    input: Words
    output: Words


class EffortOption(Struct, frozen=True, kw_only=True, tag="effort"):
    values: Words


class ToggleOption(Struct, frozen=True, kw_only=True, tag="toggle"):
    pass


class BudgetOption(Struct, frozen=True, kw_only=True, tag="budget_tokens"):
    # Many records leave one or both out.
    min: Budget | None = None
    max: Budget | None = None


OPTIONS = ("effort", "toggle", "budget_tokens")


class Model(Struct, frozen=True, kw_only=True):
    """A model as models.dev writes it."""

    id: Text
    name: Text
    release_date: datetime.date
    limit: Limits
    modalities: Modalities
    status: Text | None = None
    reasoning: bool | None = None
    reasoning_options: list[dict[str, object]] | None = None


def read_metadata(
    previous: MetadataSnapshot | None, body: bytes, etag: str | None, now: datetime.datetime
) -> MetadataSnapshot:
    """Return the new snapshot, or raise ValueError if there is nothing usable to start with."""
    document = msgspec.json.decode(body, type=dict[str, Raw])
    providers = dict(previous.providers) if previous else {}
    holds: dict[str, ProviderHold] = {}
    for name in PROVIDERS:
        try:
            providers[name] = _provider(document.get(name))
        except ValueError as error:
            hold = previous.holds.get(name) if previous else None
            holds[name] = ProviderHold(reason=str(error), since=hold.since if hold else now)
    if not providers:
        reasons = ", ".join(f"{name}: {hold.reason}" for name, hold in holds.items())
        raise ValueError(f"no usable provider ({reasons})")
    return MetadataSnapshot(
        providers=providers, holds=holds, extraction=EXTRACTION_VERSION, etag=etag
    )


def _provider(data: Raw | None) -> Provider:
    """Return the provider's models, or raise ValueError if it has to be held (MET-2)."""
    if data is None:
        raise ValueError("missing")
    models = msgspec.json.decode(
        msgspec.json.decode(data, type=dict[str, Raw]).get("models", b"{}"), type=dict[str, Raw]
    )
    if len(models) > MAX_MODELS:
        raise ValueError(f"more than {MAX_MODELS} models")
    records: dict[str, Record] = {}
    skipped: list[Skipped] = []
    for key, model in models.items():
        try:
            records[key] = _record(key, model)
        except ValueError as error:
            skipped.append(Skipped(id=key[:LONGEST_TEXT], reason=str(error)))
    if not records:
        raise ValueError("no valid model" if skipped else "no models")
    return Provider(records=records, skipped=tuple(skipped))


def _record(key: str, data: Raw) -> Record:
    try:
        # Decoded without a type first, so that the last of any duplicate keys counts (SRC-7).
        model = msgspec.convert(msgspec.json.decode(data), Model)
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if model.id != key:
        raise ValueError("the ID differs from the key")
    efforts = None
    toggle = False
    budget = None
    for option in _known_options(model.reasoning_options or []):
        match option:
            case EffortOption(values=values):
                efforts = values
            case ToggleOption():
                toggle = True
            case BudgetOption(min=int(low), max=int(high)):
                budget = (low, high)
            case BudgetOption():
                pass
    return Record(
        id=model.id,
        name=model.name,
        release_date=model.release_date,
        context=model.limit.context,
        output=model.limit.output,
        input_modalities=model.modalities.input,
        output_modalities=model.modalities.output,
        status=model.status,
        reasoning=model.reasoning,
        efforts=efforts,
        toggle=toggle,
        budget=budget,
    )


def _known_options(
    options: list[dict[str, object]],
) -> list[EffortOption | ToggleOption | BudgetOption]:
    known = [option for option in options if option.get("type") in OPTIONS]
    return msgspec.convert(known, list[EffortOption | ToggleOption | BudgetOption])
