# SPDX-License-Identifier: AGPL-3.0-or-later
import json

import pytest
from tests.support.cpa import catalogs

from gossnab.cpa.reload import judge
from gossnab.net.fetch import Answer
from gossnab.sources.table import CLIENT, GENERAL

FAILED: dict[str, object] = {"refreshed": False, "error": "hunter2"}
SKIPPED: dict[str, object] = {"refreshed": False, "skipped": True}


def problem(answer: object, *, status: int = 200, client_catalog: bool = True) -> str | None:
    body = json.dumps(answer).encode()
    result = judge(Answer(status=status, body=body), client_catalog=client_catalog)
    assert "hunter2" not in repr(result)
    assert (result.problem is None) == (result.error is None)
    return result.problem


def test_ntf_3_the_body_decides_and_not_the_status() -> None:
    answer = catalogs() | {"ok": False, "error": "devin catalog failed"}
    assert problem(answer, status=502) is None
    assert problem(catalogs(catalog=FAILED), status=200) == "cpa_unreachable"


@pytest.mark.parametrize("change", [FAILED, SKIPPED, {"source": CLIENT.url}])
def test_ntf_3_the_client_catalog_matters_only_with_codex(change: dict[str, object]) -> None:
    answer = catalogs(codex_catalog=change)
    assert problem(answer, client_catalog=False) is None
    assert problem(answer, client_catalog=True) is not None


@pytest.mark.parametrize(
    "change",
    [
        SKIPPED | {"source": "embed"},
        {"source": GENERAL.url},
        {"source": GENERAL.mirror},
        FAILED | {"source": GENERAL.url},
    ],
)
def test_ntf_5_cpa_that_reads_elsewhere_is_not_configured(change: dict[str, object]) -> None:
    assert problem(catalogs(catalog=change)) == "cpa_not_configured"


def test_ntf_4_a_catalog_that_failed_counts_before_one_that_is_read_elsewhere() -> None:
    assert problem(catalogs(catalog=FAILED, codex_catalog=SKIPPED)) == "cpa_unreachable"
    assert problem(catalogs(catalog=FAILED, codex_catalog={"source": CLIENT.url})) == (
        "cpa_unreachable"
    )


@pytest.mark.parametrize("answer", [{"error": "hunter2"}, [], {"catalogs": {"catalog": "hunter2"}}])
def test_ntf_3_an_unexpected_answer_is_a_failure(answer: object) -> None:
    assert problem(answer, status=400) == "cpa_unreachable"


@pytest.mark.parametrize("body", [b"", b"\xff", b'{"x": ' + b"[" * 500_000])
def test_ntf_3_an_answer_that_cannot_be_read_is_a_failure(body: bytes) -> None:
    assert judge(Answer(status=200, body=body), client_catalog=True).problem == "cpa_unreachable"


@pytest.mark.parametrize(
    ("source", "shown"),
    [
        ("http://user:hunter2@gossnab:8318/hunter2?t=hunter2#hunter2", "http://gossnab:8318"),
        ("http://[hunter2", "a file or an invalid URL"),
        ("http://user:hunter2", "a file or an invalid URL"),
        ("https://[::1]:8318/models.json", "https://[::1]:8318"),
        ("/home/hunter2/models.json", "a file or an invalid URL"),
    ],
)
def test_ntf_5_sources_are_shown_without_secrets(source: str, shown: str) -> None:
    body = json.dumps(catalogs(catalog={"source": source})).encode()
    result = judge(Answer(status=200, body=body), client_catalog=False)
    assert result.sources == {"catalog": shown}
