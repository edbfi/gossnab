# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import traceback
from pathlib import Path

import msgspec
import pytest

from gossnab.codex.accounts import Listing, is_active, read_listing
from gossnab.config.settings import Codex, Cpa, Secret, Sections, Settings, Storage

FILE: dict[str, object] = {
    "id": "file-id-1",
    "name": "file-name-1.json",
    "auth_index": "index-1",
    "provider": "codex",
    "disabled": False,
    "status": "active",
    "account_type": "oauth",
    "requires_sign_in": False,
    "use_siwc": False,
    "email": "someone@example.com",
    "id_token": {"plan_type": " Plus ", "chatgpt_account_id": "account-1"},
}


def listing(*files: object) -> Listing:
    return read_listing(json.dumps({"observed_at": "now", "files": files}).encode())


def asked(result: Listing) -> list[tuple[str, str, str]]:
    return [(a.auth_index.reveal(), a.account_id.reveal(), a.plan) for a in result.accounts]


@pytest.mark.parametrize(
    "change",
    [
        {},
        # Set if only one model is limited.
        {"quota_blocked": True, "cooldowns": [{"model": "gpt-example"}]},
        {"disabled": None, "requires_sign_in": None, "use_siwc": None},
        {"id": None, "name": 5, "email": []},
    ],
)
def test_an_account_is_asked(change: dict[str, object]) -> None:
    result = listing(FILE | change)
    assert asked(result) == [("index-1", "account-1", "plus")]
    assert not result.accounts[0].paused
    assert result.plan_unknown == 0


def test_an_account_that_cpa_has_paused_still_counts() -> None:
    result = listing(FILE | {"unavailable": True})
    assert asked(result) == [("index-1", "account-1", "plus")]
    assert result.accounts[0].paused


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "claude"},
        {"provider": None},
        {"disabled": True},
        {"disabled": "true"},
        {"status": "disabled"},
        {"requires_sign_in": True},
        {"use_siwc": True},
        {"account_type": "api_key"},
        {"auth_index": None},
        {"auth_index": " "},
        {"id_token": {"plan_type": "plus"}},
    ],
)
def test_an_account_is_not_asked(change: dict[str, object]) -> None:
    result = listing(FILE | change, FILE)
    assert len(result.accounts) == 1
    assert result.plan_unknown == 0


@pytest.mark.parametrize(
    "token", [None, "text", [], {}, {"plan_type": " "}, {"plan_type": 1, "chatgpt_account_id": "a"}]
)
def test_an_account_without_a_plan_is_only_counted(token: object) -> None:
    result = listing(FILE | {"id_token": token}, FILE)
    assert (len(result.accounts), result.plan_unknown) == (1, 1)
    assert listing(FILE | {"id_token": token, "disabled": True}).plan_unknown == 0


@pytest.mark.parametrize("name", ["id", "name", "auth_index", "email"])
@pytest.mark.parametrize("provider", ["codex", "gemini", None])
def test_identifiers_of_every_credential_count(name: str, provider: str | None) -> None:
    for value in ("secret-7", ["secret-7"], {"value": "secret-7"}):
        found = listing(FILE, {name: value, "provider": provider, "disabled": True}).identifiers
        assert found.occur_in("secret-7")
        assert found.occur_in("someone@example.com")
    assert listing({name: 1234567}).identifiers.occur_in("1234567")


def test_what_is_not_an_identifier() -> None:
    result = listing(FILE, "stray-file.json", ["active"], None)
    assert result.identifiers.occur_in("account-1")
    assert result.identifiers.occur_in("stray-file.json")
    assert not any(map(result.identifiers.occur_in, ("active", "codex", "oauth", "plus")))
    assert len(result.accounts) == 1


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"[]",
        b"{}",
        b'{"files": null}',
        b'{"files": {"secret-7": 1}}',
        b'{"files": ["secret-7"',
        b'{"files": ["secret-7\xff"]}',
        b'{"files": ["secret-7", ' + b"[" * 200_000,
    ],
)
def test_an_unusable_answer_is_an_error_that_quotes_nothing(data: bytes) -> None:
    with pytest.raises(ValueError, match="not a list of credentials") as caught:
        _ = read_listing(data)
    assert "secret-7" not in "".join(traceback.format_exception(caught.value))


def test_a_listing_can_be_neither_shown_nor_stored() -> None:
    result = listing(FILE)
    for shown in (repr(result), str(result), f"{result.accounts}"):
        assert not any(text in shown for text in ("file-", "index-1", "someone", "account-1"))
    for value in (result, result.accounts[0], result.identifiers):
        with pytest.raises(TypeError):
            _ = msgspec.json.encode(value)


@pytest.mark.parametrize(
    ("cpa", "codex", "expected"),
    [
        (Cpa(url="http://cpa:8317", key=Secret("k")), Codex(), True),
        (Cpa(url="http://cpa:8317", key=Secret("k")), Codex(enabled=False), False),
        (None, Codex(), False),
    ],
)
def test_active_when_management_access_is_configured(
    cpa: Cpa | None, codex: Codex, expected: bool
) -> None:
    settings = Settings(
        storage=Storage(directory=Path("unused")),
        sections=Sections(automatic={}, codex={}),
        cpa=cpa,
        codex=codex,
    )
    assert is_active(settings) is expected
