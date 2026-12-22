# SPDX-License-Identifier: AGPL-3.0-or-later
"""Codex models from connected accounts to both catalogs, with a fake CPA."""

import json
import logging
from datetime import timedelta
from unittest.mock import patch
lazy from collections.abc import Awaitable, Callable
lazy from pathlib import Path

from litestar.testing import TestClient
from tests.support.catalogs import general
from tests.support.cpa import Account, FakeCpa
from tests.support.world import stored, with_cpa
from tests.unit.codex.samples import template
lazy import pytest
lazy from tests.support.world import World

from gossnab.assembly.build import build
from gossnab.catalog.client import check_client_catalog
from gossnab.service.logs import TRACE
from gossnab.service.problems import current_problems
from gossnab.web.app import create_app

NEW = "gpt-example"
LISTING = "GET /v8/management/credentials"
CALL = "POST /v8/management/requests/api-call"


def client(*slugs: str) -> bytes:
    """Return an official client catalog whose templates have every field that is required."""
    return json.dumps({"models": [template(slug) for slug in ("gpt-official", *slugs)]}).encode()


def with_accounts(directory: Path, test: Callable[[World, FakeCpa], Awaitable[None]]) -> None:
    async def prepared(world: World, cpa: FakeCpa) -> None:
        world.fake.documents["/primary/client"] = client()
        _ = await world.check()
        await test(world, cpa)

    with_cpa(directory, prepared)


def test_a_new_model_reaches_both_catalogs(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        assert await world.ask() == 3 * 3600
        assert world.served("codex-plus") == ["model-a", "model-b", NEW]
        assert world.served("codex-pro") == ["model-a", "model-b"]
        assert world.templates() == ["gpt-official", NEW]
        publication = world.service.builder.publication
        assert publication.client is not None
        check_client_catalog(publication.client.body)
        assert cpa.requests == [LISTING, CALL]
        [call] = cpa.relayed
        assert call == {
            "auth_index": "index-anna",
            "method": "GET",
            "url": "https://chatgpt.com/backend-api/codex/models?client_version=1.2.3",
            "header": {
                "Accept": "application/json",
                "Authorization": "Bearer $TOKEN$",
                "Chatgpt-Account-Id": "account-anna",
            },
        }
        assert not current_problems(world.service)

    with_accounts(tmp_path, test)


def test_all_accounts_of_a_tier_decide(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        anna, bob = Account("anna", "plus", template(NEW)), Account("bob", "plus")
        cpa.accounts = [anna, bob]
        _ = await world.ask()
        assert NEW not in world.served("codex-plus")
        bob.models = [template(NEW)]
        _ = await world.ask(60)
        assert NEW in world.served("codex-plus")
        bob.status = 503
        _ = await world.ask(60)
        assert NEW in world.served("codex-plus")
        assert current_problems(world.service) == ["codex_incomplete"]
        # A restart during the outage changes nothing.
        async with world.restart().running():
            assert NEW in world.served("codex-plus")
        _ = await world.check(0)
        _ = await world.ask(22 * 60)
        assert NEW in world.served("codex-plus")
        _ = await world.ask(60)
        assert NEW not in world.served("codex-plus")
        assert world.templates() == ["gpt-official"]

    with_accounts(tmp_path, test)


def test_a_rejected_key_stops_passes_and_evidence_expires(
    tmp_path: Path,
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        _ = await world.ask()
        cpa.key = "changed"
        cpa.requests.clear()
        for _ in range(3):
            assert await world.ask(60) == 60
        assert await world.notify() >= 0
        assert cpa.requests == [LISTING]
        assert NEW in world.served("codex-plus")
        # Only the deadline makes this build happen.
        world.now = world.now.replace(day=world.now.day + 1)
        _ = await world.service.builder.step()
        assert NEW not in world.served("codex-plus")

    with_accounts(tmp_path, test)


def test_official_documents_take_over(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [
            Account("anna", "plus", template(NEW)),
            Account("bob", "pro", template(NEW)),
        ]
        _ = await world.ask()
        world.fake.documents["/primary/general"] = general(codex_plus=[NEW])
        _ = await world.check()
        assert world.served("codex-plus") == [NEW]
        assert NEW in world.served("codex-pro")
        assert world.templates() == ["gpt-official", NEW]
        world.fake.documents["/primary/client"] = client(NEW)
        _ = await world.check()
        assert world.templates() == ["gpt-official", NEW]
        assert NEW not in world.served("codex-pro")

    with_accounts(tmp_path, test)


def test_an_invalid_client_catalog_costs_all_codex_additions(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        with patch("gossnab.assembly.build.check_client_catalog", side_effect=ValueError):
            _ = await world.ask()
        assert world.templates() == ["gpt-official"]
        assert NEW not in world.served("codex-plus")
        assert current_problems(world.service) == ["build_failed"]

    with_accounts(tmp_path, test)


def test_a_fallback_build_is_repeated_when_a_tier_expires(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        world.now += timedelta(hours=2)
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        _ = await world.ask()
        module = world.service.codex
        assert module is not None
        expiry = world.now + timedelta(hours=24)
        world.now = expiry - timedelta(hours=1)
        with patch("gossnab.assembly.build.check_client_catalog", side_effect=ValueError):
            result = build(world.sources.inputs(world.service.settings, module.evidence))
        assert result.failure is not None
        assert result.deadline == expiry

    with_accounts(tmp_path, test)


def test_restarts_do_not_lengthen_evidence_from_a_clock_that_ran_ahead(
    tmp_path: Path,
) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        world.now += timedelta(days=30)
        _ = await world.ask()
        world.now -= timedelta(days=30)
        cpa.key = "changed"  # from here on, no pass can correct it
        for _ in range(13):
            async with world.restart().running():
                pass
            _ = await world.check(0)
            _ = await world.ask(2 * 60)
        assert NEW not in world.served("codex-plus")

    with_accounts(tmp_path, test)


def test_a_paused_account_is_left_alone_and_keeps_its_models(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW)), Account("carla", "pro")]
        _ = await world.ask()
        assert len(cpa.relayed) == 2
        cpa.accounts[0].paused = True
        _ = await world.ask(180)
        assert len(cpa.relayed) == 3  # only the other one
        assert NEW in world.served("codex-plus")
        assert "codex_incomplete" in current_problems(world.service)
        _ = await world.ask(22 * 60)
        assert NEW not in world.served("codex-plus")

    with_accounts(tmp_path, test)


async def restarted(world: World) -> None:
    service = world.restart()
    service.sources.restore()
    assert service.codex is not None
    service.codex.restore()
    _ = await world.check(0)


@pytest.mark.parametrize("status", [200, 401])
def test_a_restart_does_not_ask_the_accounts_again(tmp_path: Path, status: int) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW)), Account("carla", "pro")]
        cpa.accounts[1].status = status
        _ = await world.ask()
        for hours in (2, 1):
            await restarted(world)
            assert await world.ask(60) == hours * 3600
        assert len(cpa.relayed) == 2
        assert NEW in world.served("codex-plus")
        _ = await world.check(60)
        _ = await world.ask()
        assert len(cpa.relayed) == 4

    with_accounts(tmp_path, test)


def test_an_interrupted_pass_is_not_repeated_at_once(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus")]
        cpa.answering.clear()
        with pytest.raises(TimeoutError):
            _ = await world.ask(limit=0.5)
        cpa.answering.set()
        assert len(cpa.relayed) == 1
        await restarted(world)
        assert await world.ask() == 3 * 3600
        module = world.service.codex
        assert module is not None
        # What /status shows: no pass has been completed yet.
        assert (module.last_pass, module.version) == (None, "1.2.3")

    with_accounts(tmp_path, test)


def test_a_pass_without_any_request_does_not_delay_the_next(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus")]
        cpa.accounts[0].paused = True
        _ = await world.ask()
        cpa.accounts[0].paused = False
        await restarted(world)
        _ = await world.check()
        _ = await world.ask()
        assert len(cpa.relayed) == 1

    with_accounts(tmp_path, test)


def test_a_withheld_template_stays_withheld_while_an_account_is_paused(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [
            Account("anna", "plus", template(NEW, description="one")),
            Account("carla", "plus", template(NEW, description="other")),
        ]
        _ = await world.ask()
        cpa.accounts[0].paused = True
        for _ in range(3):
            _ = await world.ask(12 * 60)
            assert NEW not in world.templates()

    with_accounts(tmp_path, test)


def test_a_clock_that_was_set_back_does_not_prolong_the_wait(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus")]
        _ = await world.ask()
        await restarted(world)
        assert await world.ask(-2 * 24 * 60) == 3 * 3600

    with_accounts(tmp_path, test)


def test_an_account_that_fails_ends_the_models_even_beside_a_paused_one(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        names = ("anna", "carla", "someone")
        cpa.accounts = [Account(name, "plus", template(NEW)) for name in names]
        _ = await world.ask()
        cpa.accounts[0].paused = True
        cpa.accounts[1].status = 503
        _ = await world.ask(23 * 60)
        assert NEW in world.served("codex-plus")
        _ = await world.ask(2 * 60)
        assert NEW not in world.served("codex-plus")

    with_accounts(tmp_path, test)


def test_a_paused_account_does_not_block_the_others_of_its_plan(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account(name, "plus", template(NEW)) for name in ("anna", "carla")]
        _ = await world.ask()
        cpa.accounts[0].paused = True
        for _ in range(3):
            _ = await world.ask(20 * 60)
            assert NEW in world.served("codex-plus")
        cpa.accounts[1].models = []
        _ = await world.ask(180)
        assert NEW not in world.served("codex-plus")

    with_accounts(tmp_path, test)


def test_the_last_version_from_npm_survives_a_restart(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus")]
        _ = await world.ask()
        world.fake.documents["/primary/codex-version"] = b"unusable"
        world.restart().sources.restore()
        _ = await world.check()
        _ = await world.ask()
        assert [str(call["url"]).rpartition("=")[2] for call in cpa.relayed] == ["1.2.3"] * 2

    with_accounts(tmp_path, test)


def test_npm_is_asked_and_shown_only_if_its_version_matters(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus")]
        world.fake.documents["/primary/codex-version"] = b'{"x": ' + b"[" * 500_000
        _ = world.restart()
        _ = await world.check()
        # The first pass goes ahead without it, with the version a template needs.
        _ = await world.ask()
        assert str(cpa.relayed[0]["url"]).endswith("=1.0.0")
        status = TestClient(create_app(world.service)).get("/status")
        assert '"codex-version":{"state":"failing"' in status.text
        world.configuration += '[codex]\nclient_version = "9.9.9"\n'
        _ = world.restart()
        _ = await world.check()
        _ = await world.ask()
        assert str(cpa.relayed[1]["url"]).endswith("=9.9.9")
        assert "codex-version" not in TestClient(create_app(world.service)).get("/status").text

    with_accounts(tmp_path, test)


def test_a_manual_model_replaces_the_confirmed_one(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        world.configuration += (
            f'[[models]]\nsection = "codex-plus"\nid = "{NEW}"\n'
            "entry = { context_length = 10, max_completion_tokens = 5 }\n"
        )
        _ = world.restart()
        _ = await world.check()
        _ = await world.ask()
        assert world.served("codex-plus") == ["model-a", "model-b", NEW]
        # Without a selected addition the template is not published.
        assert world.templates() == ["gpt-official"]

    with_accounts(tmp_path, test)


def test_problems_are_named_without_naming_accounts(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        revealing = template(NEW, description="Made for anna@example.org")
        cpa.accounts = [Account("anna", "plus", revealing), Account("bob", None)]
        _ = await world.ask()
        assert current_problems(world.service) == ["codex_plan_unknown", "codex_withheld"]
        assert NEW not in world.served("codex-plus")

    with_accounts(tmp_path, test)


def test_a_failed_listing_keeps_the_evidence(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template(NEW))]
        _ = await world.ask()
        cpa.status = 500
        assert await world.ask(60) == 60  # tried again sooner than usual
        assert NEW in world.served("codex-plus")
        assert current_problems(world.service) == ["codex_incomplete"]

    with_accounts(tmp_path, test)


def test_the_first_pass_waits_for_its_sources(tmp_path: Path) -> None:
    async def test(world: World, cpa: FakeCpa) -> None:
        _ = world.restart()
        assert await world.ask() < 60
        assert not cpa.requests

    with_cpa(tmp_path, test)


def test_nothing_names_an_account(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(TRACE)
    monkeypatch.setenv("GOSSNAB_DATA_DIR", str(tmp_path))

    async def test(world: World, cpa: FakeCpa) -> None:
        revealing = template("gpt-anna", description="for account-anna")
        cpa.accounts = [
            Account("anna", "plus", template(NEW), revealing),
            Account("carla", "pro"),
        ]
        cpa.accounts[1].status = 401
        _ = await world.ask()
        # Not started: only what the endpoints show matters here.
        http = TestClient(create_app(world.service))
        shown = [http.get(path).text for path in ("/status", "/health", "/models.json")]
        shown += [
            http.get("/codex_client_models.json").text,
            caplog.text,
            repr(world.service.codex and (world.service.codex.evidence, world.service.codex.error)),
        ]
        shown += stored(tmp_path)
        assert any(NEW in text for text in shown)
        assert "status 401" in caplog.text  # why the account is incomplete
        for name in ("anna", "carla"):
            assert not [text for text in shown if name in text]

    with_accounts(tmp_path, test)


@pytest.mark.parametrize("enabled", [True, False])
def test_the_module_is_active_unless_it_is_switched_off(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, enabled: bool
) -> None:
    caplog.set_level(logging.INFO)

    async def test(world: World, _: FakeCpa) -> None:
        if not enabled:
            world.configuration += "[codex]\nenabled = false\n"
        async with world.restart().running():
            assert (world.service.codex is not None) == enabled
        assert ("Codex module is active" in caplog.text) == enabled

    with_cpa(tmp_path, test)


def test_the_log_does_not_name_a_model_that_is_withheld_for_an_identifier(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(TRACE)

    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [Account("anna", "plus", template("account-carla"))]
        _ = await world.ask()
        assert "account-carla" in world.served("codex-plus")
        caplog.clear()
        cpa.accounts.append(Account("carla", "pro"))
        _ = await world.ask(180)
        assert "account-carla" not in world.served("codex-plus")
        assert "no longer added" in caplog.text
        assert "carla" not in caplog.text

    with_accounts(tmp_path, test)


def test_the_log_says_why_a_codex_model_is_left_out(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(TRACE)

    async def test(world: World, cpa: FakeCpa) -> None:
        cpa.accounts = [
            Account("anna", "plus", template(NEW, description="one")),
            Account("carla", "plus", template(NEW, description="other")),
        ]
        _ = await world.ask()
        assert f"{NEW!r}: template_mismatch" in caplog.text

    with_accounts(tmp_path, test)
