# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from gossnab.sources.ultra_page import read_ultra_page

OFFICIAL = {"gemini-official-1", "gemini-unlisted-1"}


@pytest.mark.parametrize(
    ("text", "confirmed"),
    [
        ("| `gemini-b-latest`, `gemini-a-1.5` |", ["gemini-a-1.5", "gemini-b-latest"]),
        ("``gemini-double`` and `gemini-image-1`", ["gemini-double", "gemini-image-1"]),
        ("gemini-plain [Name](/models/gemini-link)", []),
        ("`models/gemini-a` `gemini-a b` `Gemini-A` `gemini-` `gemini-a.`", []),
        ("`/usage`gemini-between`/status`", []),
        ("```\n`gemini-block`\n```\na stray ` here\n`gemini-after`", ["gemini-after"]),
        ("~~~~ md\n`gemini-block`\n~~~\n`gemini-still`\n~~~~\n`gemini-after`", ["gemini-after"]),
        ("```\n`gemini-never-closed`", []),
        (
            "> ```\n> `gemini-quoted`\n> ```\n- ~~~\n  `gemini-listed`\n  ~~~\n`gemini-after`",
            ["gemini-after"],
        ),
        ("1. ```\n   `gemini-listed`\n   ```\n`gemini-after`", ["gemini-after"]),
        ("`` write `gemini-inner` ``", []),
    ],
)
def test_ult_1_confirms_whole_code_spans_that_are_google_ids(
    text: str, confirmed: list[str]
) -> None:
    page = f"# Models\n\n`gemini-official-1`\n\n{text}\n".encode()
    snapshot = read_ultra_page(page, OFFICIAL)
    assert snapshot.ids == tuple(sorted(["gemini-official-1", *confirmed]))


@pytest.mark.parametrize(
    "page",
    [b"", b"`gemini-other-1`", b"gemini-official-1", b"`gemini-official-1` \xff"],
)
def test_ult_2_rejects_a_page_without_an_official_id_or_not_in_utf_8(page: bytes) -> None:
    with pytest.raises(ValueError, match=r"official|utf-8"):
        _ = read_ultra_page(page, OFFICIAL)


def test_ult_2_accepts_any_google_id_while_the_section_is_empty() -> None:
    assert read_ultra_page(b"`gemini-new-1`", ()).ids == ("gemini-new-1",)
    with pytest.raises(ValueError, match="official"):
        _ = read_ultra_page(b"nothing", ())
