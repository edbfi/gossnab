# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from msgspec import Raw

from gossnab.catalog.general import assemble, check_sections, section_ids, split
from gossnab.catalog.sections import DECODED


@pytest.mark.parametrize(
    "data",
    [
        b"[]",
        b"null",
        b'"claude"',
        b'{"claude": [], "claude": []}',
        # CPA ignores case in field names, so it would read this section too.
        b'{"claude": [], "Claude": [null]}',
        b'{"DEVIN": []}',
    ],
)
def test_off_1_rejects_the_document(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"."):
        _ = split(data)


def test_off_5_sections_keep_their_bytes_and_order() -> None:
    entry = rb'{ "id":"a", "big": 123456789012345678901234567890, "x": [1.50, 1e400, "\u00e9\/"] }'
    sections = {
        "xai": b"[ " + entry + b" ,\n  " + entry.replace(b'"a"', b'"b"') + b" ]",
        "future": b'{"any": [ 1E5 ]}',
        "claude": b"[]",
    }
    data = b"{\n" + b" , ".join(b'"%s" : %s' % (k.encode(), v) for k, v in sections.items()) + b"}"
    found = split(data)
    assert [(name, bytes(raw)) for name, raw in found.items()] == list(sections.items())
    assert list(split(assemble(found)).items()) == list(found.items())


@pytest.mark.parametrize(
    "fields",
    [
        "",
        '"created": 9223372036854775807, "context_length": -9223372036854775808',
        '"created": -0',
        '"created": null, "thinking": null, "supportedInputModalities": null, "name": null',
        '"supports_decisions": false, "supported_parameters": []',
        '"thinking": {"min": 0, "max": 5, "zero_allowed": true, "levels": ["low"], "modes": null}',
        '"native_capabilities": {"web_search": true, "other": [1, {}]}',
        '"config": {"override_header": {"User-Agent": "x"}, "other": 1}',
        '"unknown": 1.5, "other": 1e999',
    ],
)
def test_3_2_typed_fields_accept(fields: str) -> None:
    section = Raw(f'[{{"id": " a "{", " if fields else ""}{fields}}}]'.encode())
    assert section_ids(section) == {"a"}


@pytest.mark.parametrize(
    "fields",
    [
        *(
            f'"{name}": 1'
            for name in ("object", "owned_by", "type", "display_name", "name", "version")
        ),
        '"description": []',
        *(
            f'"{name}": {value}'
            for name in ("created", "inputTokenLimit", "outputTokenLimit", "context_length")
            for value in ("1.0", "1e3", '"1"', "true", "9223372036854775808")
        ),
        '"max_completion_tokens": -9223372036854775809',
        '"supports_web_search": 1',
        '"supports_decisions": "true"',
        '"supportedGenerationMethods": "a"',
        '"supported_parameters": [1]',
        '"supportedInputModalities": [null]',
        '"supportedOutputModalities": {}',
        '"thinking": []',
        '"thinking": {"min": 1.0}',
        '"thinking": {"max": "1"}',
        '"thinking": {"zero_allowed": 0}',
        '"thinking": {"dynamic_allowed": "x"}',
        '"thinking": {"disable_type": true}',
        '"thinking": {"levels": "low"}',
        '"thinking": {"modes": [1]}',
        '"native_capabilities": true',
        '"native_capabilities": {"web_search": 1}',
        '"native_capabilities": {"tool_search": "x"}',
        '"config": "x"',
        '"config": {"override_header": []}',
        '"config": {"override_header": {"a": 1}}',
        # CPA ignores case in field names, so it would read these too.
        '"ID": "b"',
        '"Created": "x"',
        '"thinking": {"Min": "x"}',
        '"config": {"Override_header": 1}',
    ],
)
@pytest.mark.parametrize("name", ["claude", "devin"])
def test_3_2_typed_fields_reject(name: str, fields: str) -> None:
    section = Raw(f'[{{"id": "a"}}, {{"id": "b", {fields}}}]'.encode())
    with pytest.raises(ValueError, match=f"^{name}: "):
        check_sections({name: section})


@pytest.mark.parametrize(
    "section",
    [
        "{}",
        "1",
        "[null]",
        "[1]",
        "[[]]",
        "[{}]",
        '[{"id": null}]',
        '[{"id": 1}]',
        '[{"id": " \\t\\u00a0"}]',
        '[{"id": "a"}, {"id": "a"}]',
        '[{"id": "a"}, {"id": "\\u0061 "}]',
    ],
)
def test_3_2_cpa_rejects_the_section(section: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        _ = section_ids(Raw(section.encode()))


def test_3_2_ids_are_case_sensitive() -> None:
    assert section_ids(Raw(b'[{"id": "a"}, {"id": "A"}]')) == {"a", "A"}


@pytest.mark.parametrize("section", [None, Raw(b"null"), Raw(b"[]")])
def test_3_2_an_absent_section_is_empty(section: Raw | None) -> None:
    assert section_ids(section) == frozenset()


def test_3_2_only_sections_cpa_decodes_are_checked() -> None:
    bad = Raw(b"[null]")
    check_sections({"gemini-cli": bad, "future": bad})
    for name in DECODED:
        with pytest.raises(ValueError, match=f"^{name}: "):
            check_sections({name: bad})
