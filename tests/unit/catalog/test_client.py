# SPDX-License-Identifier: AGPL-3.0-or-later
import json

import pytest

from gossnab.catalog.client import check_client_catalog

TEMPLATE: dict[str, object] = {
    "slug": "gpt-example",
    "display_name": "GPT Example",
    "description": "Synthetic",
    "base_instructions": "Be brief.",
    "minimal_client_version": "1.0.0",
    "visibility": "list",
    "default_reasoning_level": "low",
    "context_window": 100,
    "max_context_window": 100,
    "priority": 0,
    "supported_reasoning_levels": [{"effort": "low"}, {"effort": " high ", "description": "x"}],
    "unknown": {"any": [None]},
}


def catalog(*changes: dict[str, object]) -> bytes:
    return json.dumps({"models": [TEMPLATE | change for change in changes], "other": 1}).encode()


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"supports_reasoning_effort_updates": False},
        {"default_reasoning_level": " high"},
        # CPA reads numbers as floats here, unlike in the general catalog.
        {"context_window": 1e2, "priority": 3.0},
    ],
)
def test_cli_2_accepts(change: dict[str, object]) -> None:
    check_client_catalog(catalog(change, {"slug": "GPT-example"}))


BAD_CHANGES: list[dict[str, object]] = [
    {"default_reasoning_level": "high\x1c"},  # Python's strip() would remove it, CPA does not
    *(
        {name: value}
        for name in (
            "slug",
            "display_name",
            "description",
            "base_instructions",
            "minimal_client_version",
            "visibility",
            "default_reasoning_level",
        )
        for value in (None, " \n", 1)
    ),
    *(
        {name: value}
        for name in ("context_window", "max_context_window")
        for value in (None, "100", True, 0, -1, 99.5, 2**64)
    ),
    {"context_window": 101},
    *({"priority": value} for value in (None, -1, 0.5)),
    *(
        {"supported_reasoning_levels": json.loads(value)}
        for value in (
            "null",
            "[]",
            '["low"]',
            "[{}]",
            '[{"effort": " "}]',
            '[{"effort": "low"}, {"effort": "low "}]',
            '[{"effort": "high"}]',
        )
    ),
    *({"supports_reasoning_effort_updates": value} for value in (None, "true", 1)),
    {"slug": " gpt-other "},
]


@pytest.mark.parametrize("change", BAD_CHANGES)
def test_cli_2_one_bad_template_rejects_the_document(change: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"."):
        check_client_catalog(catalog({"slug": "gpt-other"}, change))


@pytest.mark.parametrize("name", [name for name in TEMPLATE if name != "unknown"])
def test_cli_2_requires(name: str) -> None:
    template = {key: value for key, value in TEMPLATE.items() if key != name}
    with pytest.raises(ValueError, match=name):
        check_client_catalog(json.dumps({"models": [template]}).encode())


@pytest.mark.parametrize(
    "data",
    [
        b"[]",
        b"{}",
        b'{"models": []}',
        b'{"models": null}',
        b'{"models": [null]}',
        catalog({}).replace(b'"other"', b'"Models"'),
        catalog({}).replace(b'"other"', b'"models"'),
        catalog({}).replace(b"[null]", b"[1e999]"),
    ],
)
def test_cli_1_rejects_the_document(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"."):
        check_client_catalog(data)
