# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from tests.unit.codex.samples import fields, template, without

from gossnab.codex.entries import build_entry
lazy from gossnab.codex.templates import Template


def entry(given: Template, limit: int | None = None) -> dict[str, object]:
    return fields(build_entry("codex-pro", given, limit))


def test_8_5_an_entry_in_full() -> None:
    given = template(input_modalities=["video", "audio", "image", "text"], context_window=1000.0)
    assert bytes(build_entry("codex-pro", given, 500)).decode() == (
        '{"id":"gpt-example","object":"model","owned_by":"openai","type":"openai",'
        '"display_name":"GPT Example","description":"Synthetic",'
        '"context_length":1000,"max_completion_tokens":500,'
        '"supportedInputModalities":["text","image","audio"],"supportedOutputModalities":["text"],'
        '"thinking":{"levels":["low"],"modes":["ultra"]},"native_capabilities":{"web_search":true}}'
    )


def test_bld_1_what_is_not_known_is_left_out() -> None:
    assert "max_completion_tokens" not in entry(template())
    for given in (without("input_modalities"), template(input_modalities=["video"])):
        assert "supportedInputModalities" not in entry(given)
    for given in (without("supports_search_tool"), template(supports_search_tool=None)):
        assert "native_capabilities" not in entry(given)
    assert entry(template(supports_search_tool=False))["native_capabilities"] == {
        "web_search": False
    }


@pytest.mark.parametrize(
    ("efforts", "thinking"),
    [
        (["low", "max"], {"levels": ["low", "max"]}),
        (["persistent", "low", "ultra"], {"levels": ["low"], "modes": ["persistent", "ultra"]}),
        (["ultra"], {"modes": ["ultra"]}),
    ],
)
def test_8_5_ultra_and_persistent_are_modes(efforts: list[str], thinking: object) -> None:
    levels = [{"effort": effort} for effort in efforts]
    assert entry(template(supported_reasoning_levels=levels))["thinking"] == thinking
