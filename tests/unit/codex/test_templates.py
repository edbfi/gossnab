# SPDX-License-Identifier: AGPL-3.0-or-later
import json

import pytest
from tests.unit.codex.samples import TEMPLATE, template, without

from gossnab.codex.templates import Identifiers, agreed_template, filter_template, is_complete
lazy from gossnab.codex.templates import Template

FILTERED: list[tuple[Template, list[Template], Template]] = [
        ({"a": 1, "b": 2}, [{"a": 5}], {"a": 1}),
        ({"a": 1, "b": 2}, [{"a": 5}, {"b": 5}], {"a": 1, "b": 2}),
        # Codex may need what all official objects have in a place.
        ({"a": {"b": 1}}, [{"a": {"b": 1, "c": 2}}, {"a": {"c": 1}}], {}),
        ({"a": {"b": 1}}, [{"a": {"b": 1, "c": 2}}, {"a": {"b": 1}}], {"a": {"b": 1}}),
        # A field that is always null keeps its place, an item of a list does not.
        ({"a": "x", "b": ["x", None]}, [{"a": None, "b": [None]}], {"a": None, "b": [None]}),
        # Codex may read a number into an unsigned integer of 32 bits.
        ({"a": 1, "b": 1.5}, [{"a": 0.5, "b": 0.5}], {"a": 1, "b": 1.5}),
        ({"a": 1.5, "b": 1.0, "c": -1, "d": 2**32, "e": 2**32 - 1}, [dict.fromkeys("abcde", 1)], {"e": 2**32 - 1}),
        ({"a": -2, "b": 2**33}, [{"a": -1, "b": 2**32}], {"a": -2, "b": 2**33}),
        ({"a": {"b": 1.5, "c": 1}}, [{"a": {"b": 1, "c": 1}}], {}),
        # A boolean is not a number.
        ({"a": True, "b": 1, "c": "1"}, [{"a": 1, "b": False, "c": 1}], {}),
        ({"a": None}, [{"a": 1}], {}),
        ({"a": None}, [{"a": 1}, {"a": None}], {"a": None}),
        # Null in every official template.
        ({"a": "text", "b": {"c": 1}}, [{"a": None}, {"a": None, "b": {"c": None}}], {"a": None, "b": {"c": None}}),
        ({"a": {"x": 1, "y": 2}}, [{"a": {"x": 1}}], {"a": {"x": 1}}),
        ({"a": {"x": 1, "y": 2}}, [{"a": None}, {"a": {"y": 1}}, {"a": {"z": 1}}], {"a": {"y": 2}}),
        ({"a": [{"x": 1, "y": 2}, {"y": 3}]}, [{"a": [{"x": 1}]}], {"a": [{"x": 1}, {}]}),
        ({"a": [{"x": 1, "y": 2}]}, [{"a": []}, {"a": [{"x": 1}, {"y": 1}]}], {"a": [{"x": 1, "y": 2}]}),
        # Compared with the same list only.
        ({"a": [{"x": 1}]}, [{"a": [{"y": 1}], "b": [{"x": 1}]}], {"a": [{}]}),
        ({"a": ["text", {"x": 1}, 1]}, [{"a": ["other"]}], {"a": ["text"]}),
        ({"a": ["text"]}, [{"a": []}], {"a": []}),
        ({"a": [[1, "b"]]}, [{"a": [[1]]}], {"a": [[1]]}),
    ]  # fmt: skip


@pytest.mark.parametrize(("given", "official", "expected"), FILTERED)
def test_cdx_11_only_known_fields_with_known_types_are_kept(
    given: dict[str, object], official: list[dict[str, object]], expected: dict[str, object]
) -> None:
    filtered = filter_template(given, official)
    assert json.dumps(filtered) == json.dumps(
        expected | {"upgrade": None, "availability_nux": None}
    )


@pytest.mark.parametrize("name", ["upgrade", "availability_nux"])
def test_cdx_11_promotional_messages_are_always_null(name: str) -> None:
    promoted = {name: {"message": "Try it"}}
    for given in (template(**promoted), without(name)):
        filtered = filter_template(given, [template(**promoted)])
        assert name in filtered
        assert filtered[name] is None


OPTIONAL = {"available_in_plans", "supports_search_tool", "input_modalities"}


@pytest.mark.parametrize(
    "name", sorted(TEMPLATE.keys() - OPTIONAL - {"upgrade", "availability_nux"})
)
def test_cdx_24_requires(name: str) -> None:
    assert is_complete(filter_template(template(), [TEMPLATE]))
    assert not is_complete(filter_template(without(name), [TEMPLATE]))


@pytest.mark.parametrize(
    "messages",
    [None, {}, {"instructions_template": ""}, {"instructions_template": " \n"}, {"other": "text"}],
)
def test_example_20_model_messages_need_instructions(messages: object) -> None:
    given = template(model_messages=messages)
    assert not is_complete(filter_template(given, [TEMPLATE, given]))


@pytest.mark.parametrize(
    "change",
    [
        {"visibility": "hide"},
        {"shell_type": None},
        {"shell_type": "unknown"},
        {"truncation_policy": {"mode": "tokens"}},
        {"truncation_policy": {"mode": "tokens", "limit": 1.5}},
        {"input_modalities": ["text", "video"]},
        {"priority": 2**31},
        {"context_window": 1000.0},
        {"max_context_window": 1000.0},
        {"supported_reasoning_levels": [{"effort": "low"}]},
        {"multi_agent_reasoning_effort": ""},
        {
            "model_messages": {
                "instructions_template": "Hi",
                "guardian_v2": {"reasoning_effort": ""},
            }
        },
        {
            "model_messages": {
                "instructions_template": "Hi",
                "guardian_v2": {"async_classifier_mode": "x"},
            }
        },
    ],
)
def test_cdx_24_codex_would_reject_the_list(change: dict[str, object]) -> None:
    given = template(**change)
    assert not is_complete(filter_template(given, [TEMPLATE, given]))


def test_cdx_24_a_number_that_cpa_cannot_read_is_not_complete() -> None:
    official = [template(limit=0.5)]
    assert is_complete(filter_template(template(limit=10**300), official))
    assert not is_complete(filter_template(template(limit=10**400), official))


def test_cdx_12_only_published_differences_count() -> None:
    reordered = dict(reversed(template().items()))
    same = [template(new="a"), reordered | {"new": "b"}, template(upgrade={"to": "x"})]
    agreed = agreed_template(same, [TEMPLATE])
    assert agreed is not None
    assert agreed == agreed_template(reversed(same), [TEMPLATE])
    assert agreed_template([template(), template(priority=1)], [TEMPLATE]) is None


FOUND: list[object] = [
    "alice@example.com",
    "Write to ALICE@Example.COM.",
    {"alice@example.com": 1},
    {"a": [{"b": [None, 1, {"c": "x alice@example.com"}]}]},
    {"a": {"ALICE@example.com x": {}}},
    # Fullwidth, a zero-width space, a soft hyphen, and percent encoding in a link.
    "\uff41\uff4c\uff49\uff43\uff45\uff20example.com",
    "alice\u200b@exam\u00adple.com",
    "https://example.com/?to=alice%40example.com",
    # Composed and decomposed, and the two lower-case forms of one letter.
    "zoe\u0308-Stra\u00dfe",
    "ZO\u00cb-STRASSE",
    "x-1234567-y",
]


@pytest.mark.parametrize("value", FOUND)
def test_cdx_16_finds(value: object) -> None:
    identifiers = Identifiers([" alice@example.com ", "zo\u00eb-strasse", "1234567"])
    assert identifiers.occur_in(value)


def test_cdx_16_does_not_find() -> None:
    # Five characters are too short, also if invisible ones make them more.
    identifiers = Identifiers(["", "short", "a\u200bb\u200bc\u200b", "alice@example.com"])
    for value in ("shortcut abc", "alice", "example.com", {"alice": "@example.com"}, 5, None):
        assert not identifiers.occur_in(value)


def test_cdx_16_nesting_does_not_hide_anything() -> None:
    value: object = "alice@example.com"
    for _ in range(50_000):
        value = [value]
    assert Identifiers(["alice@example.com"]).occur_in(value)
