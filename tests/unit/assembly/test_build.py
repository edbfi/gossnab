# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime

import pytest
from msgspec import Raw
from tests.support.catalogs import general

from gossnab.assembly.build import Inputs, build
from gossnab.catalog.general import assemble, split
from gossnab.catalog.holds import GeneralSnapshot
from gossnab.catalog.strict_json import MAX_BYTES
from gossnab.config.load import load_settings
from gossnab.config.settings import ManualEntry, ManualModel

MODEL = ManualModel(
    section="claude",
    id="claude-example-6",
    entry=ManualEntry(context_length=10, max_completion_tokens=5),
)


@pytest.mark.parametrize(("room", "added"), [(1000, True), (10, False)])
def test_mrg_3_and_4_additions_that_do_not_fit_are_left_out(room: int, added: bool) -> None:
    sections = split(general()) | {"unknown": Raw(b'""')}
    filler = MAX_BYTES - room - len(assemble(sections))
    sections["unknown"] = Raw(b'"' + b"x" * filler + b'"')
    result = build(
        Inputs(
            now=datetime(2026, 12, 1, tzinfo=UTC),
            general=GeneralSnapshot(sections=sections, holds={}, etag=None),
            client=None,
            metadata=None,
            confirmation=None,
            evidence=None,
            sections=load_settings({"GOSSNAB_DATA_DIR": "/data"}).sections,
            models=(MODEL,),
        )
    )
    assert result.general is not None
    assert (b"claude-example-6" in result.general) == added
    assert (result.failure is None) == added
    assert added or result.general == assemble(sections)
