# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from msgspec import Raw

from gossnab.assembly.merge import append

NEW = Raw(b'{"id":"new"}')


@pytest.mark.parametrize(
    ("official", "merged"),
    [
        (b'[{"id": "a"}]', b'[{"id": "a"},{"id":"new"}]'),
        # Taking the addition out again leaves every official byte (invariant 1 of 16.2).
        (b'[ {"id": "]"}\n ]', b'[ {"id": "]"}\n ,{"id":"new"}]'),
        (b"[\n]", b'[\n{"id":"new"}]'),
        (b"null", b'[{"id":"new"}]'),
        (None, b'[{"id":"new"}]'),
    ],
)
def test_mrg_1_additions_follow_the_official_entries(official: bytes | None, merged: bytes) -> None:
    other = {"kimi": Raw(b'[ { "id":"k" } ]')}
    sections = other if official is None else {"claude": Raw(official), **other}
    result = append(sections, {"claude": [NEW], "gemini": []})
    assert {name: bytes(section) for name, section in result.items()} == {
        "claude": merged,
        "kimi": bytes(other["kimi"]),
    }
