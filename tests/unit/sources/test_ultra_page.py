# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime, timedelta

import pytest

from gossnab.sources.ultra_page import read_ultra_page

NOW = datetime(2026, 12, 1, tzinfo=UTC)
OFFICIAL = {"gemini-official-1", "gemini-unlisted-1"}


@pytest.mark.parametrize(
    ("text", "confirmed"),
    [
        ("| `gemini-b-latest`, `gemini-a-1.5` |", ["gemini-a-1.5", "gemini-b-latest"]),
        ("``gemini-double`` and `gemini-image-1`", ["gemini-double", "gemini-image-1"]),
        ("gemini-plain [Name](/models/gemini-link)", []),
        ("`models/gemini-a` `gemini-a b` `Gemini-A` `gemini-` `gemini-a.`", []),
        ("`/usage`gemini-between`/status`", []),
        ("```\ngemini-block\n```\na stray ` here\n`gemini-after`", ["gemini-after"]),
    ],
)
def test_ult_1_confirms_whole_code_spans_that_are_google_ids(
    text: str, confirmed: list[str]
) -> None:
    page = f"# Models\n\n`gemini-official-1`\n\n{text}\n".encode()
    snapshot = read_ultra_page(page, official=OFFICIAL, now=NOW)
    assert snapshot.ids == tuple(sorted(["gemini-official-1", *confirmed]))


@pytest.mark.parametrize(
    "page",
    [b"", b"`gemini-other-1`", b"gemini-official-1", b"`gemini-official-1` \xff"],
)
def test_ult_2_rejects_a_page_without_an_official_id_or_not_in_utf_8(page: bytes) -> None:
    with pytest.raises(ValueError, match=r"official|utf-8"):
        _ = read_ultra_page(page, official=OFFICIAL, now=NOW)


def test_ult_3_confirms_until_7_days_after_the_check() -> None:
    snapshot = read_ultra_page(b"`gemini-official-1`", official=OFFICIAL, now=NOW)
    end = NOW + timedelta(days=7)
    assert snapshot.expires_at == end
    assert snapshot.confirms("gemini-official-1", end - timedelta(microseconds=1))
    assert not snapshot.confirms("gemini-official-1", end)
    assert not snapshot.confirms("gemini-unlisted-1", NOW)
