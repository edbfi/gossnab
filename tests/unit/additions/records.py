# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic public records, and a look into the entries made from them."""

from datetime import UTC, date, datetime

import msgspec

from gossnab.sources.models_dev import Record
lazy from gossnab.additions.entries import Addition

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
# A model that passes every rule of the Google sections but the confirmation for Ultra.
RECORD = Record(
    id="gemini-example-5",
    name="Gemini Example 5",
    release_date=date(2026, 12, 1),
    context=1_000_000,
    output=32_768,
    input_modalities=("text",),
    output_modalities=("text",),
    efforts=("low", "high"),
)


def fields(addition: Addition) -> dict[str, object]:
    return msgspec.json.decode(addition.entry, type=dict[str, object])
