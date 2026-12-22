# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns models.dev's catalog into checked records (6.4)."""

lazy import datetime

from msgspec import Struct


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
