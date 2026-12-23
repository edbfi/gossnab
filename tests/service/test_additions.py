# SPDX-License-Identifier: AGPL-3.0-or-later
"""Added models from the sources to the publication, without waiting."""

import asyncio
import json
import os
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast
from unittest.mock import patch
lazy from pathlib import Path

from msgspec import Raw, structs
from tests.support.catalogs import general, metadata, model, ultra_page
from tests.support.world import World, scenario
lazy import pytest

from gossnab.additions.entries import Addition, Official, build_addition
from gossnab.assembly.build import build
from gossnab.assembly.report import left_out
from gossnab.catalog.general import split
from gossnab.catalog.holds import MAX_REMOVED_CHARS
from gossnab.catalog.sections import SECTIONS
from gossnab.cli.check import check
from gossnab.net.fetch import open_session
from gossnab.service.problems import current_problems
lazy from gossnab.sources.models_dev import Record

OFFICIAL = ["model-a", "model-b"]

type Origin = Literal["metadata", "manual"]


def entry(world: World, section: str, name: str) -> dict[str, object]:
    document = world.service.builder.publication.general
    assert document is not None
    entries = cast("list[dict[str, object]]", json.loads(bytes(split(document.body)[section])))
    return next(entry for entry in entries if entry["id"] == name)


def reasons(world: World) -> dict[tuple[str, str | None], str]:
    report = world.service.builder.report
    assert report is not None
    lines = left_out(report, world.service.settings.sections.automatic)
    return {(line.section, line.id): line.reason for line in lines}


def test_an_addition_makes_way_for_the_official_entry(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.fake.documents["/primary/metadata"] = metadata(anthropic=[model("claude-example-6")])
        _ = await world.check()
        assert world.served("claude") == [*OFFICIAL, "claude-example-6"]
        assert entry(world, "claude", "claude-example-6")["thinking"] == {
            "zero_allowed": False,
            "dynamic_allowed": True,
            "levels": ["low", "medium", "high", "max"],
        }
        world.fake.documents["/primary/general"] = general(claude=["claude-example-6"])
        _ = await world.check()
        assert entry(world, "claude", "claude-example-6") == {"id": "claude-example-6"}
        assert reasons(world)["claude", "claude-example-6"] == "official"

    scenario(test, tmp_path)


def test_a_new_claude_name_needs_attention_until_added_manually(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.fake.documents["/primary/metadata"] = metadata(
            anthropic=[model("nova-7", type="chat"), model("vector", type="embedding")],
            google=[model("gemini-example-5", type="embedding")],
        )
        _ = await world.check()
        assert reasons(world)["claude", "nova-7"] == "id_pattern"
        assert reasons(world)["claude", "vector"] == "model_type"
        assert reasons(world)["gemini", "gemini-example-5"] == "model_type"
        assert current_problems(world.service) == ["claude_id_pattern"]

        world.configuration = '[[models]]\nsection = "claude"\nid = "nova-7"\nfrom = "anthropic"\n'
        _ = world.restart()
        _ = await world.check()
        assert world.served("claude") == [*OFFICIAL, "nova-7"]
        assert not current_problems(world.service)

    scenario(test, tmp_path)


def test_the_ultra_page_decides_for_its_section(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        new = "gemini-example-5"
        world.fake.documents["/primary/metadata"] = metadata(google=[model(new)])
        _ = await world.check()
        assert [new in world.served(s) for s in ("gemini", "aistudio", "google-ultra")] == [
            *(True, True, False)
        ]
        assert reasons(world)["google-ultra", new] == "not_confirmed"
        world.fake.documents["/primary/ultra"] = ultra_page(new)
        _ = await world.check()
        assert new in world.served("google-ultra")

    scenario(test, tmp_path)


def test_a_confirmation_ends_after_7_days_without_any_poll(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        new = "gemini-example-5"
        world.fake.documents["/primary/metadata"] = metadata(google=[model(new)])
        world.fake.documents["/primary/ultra"] = ultra_page(new)
        _ = await world.check()
        world.now += timedelta(days=7, seconds=-1)
        world.service.builder.build()
        assert new in world.served("google-ultra")
        world.now += timedelta(seconds=1)
        # Nothing has changed, so only the deadline makes this build happen.
        _ = await asyncio.wait_for(world.service.builder.step(), 5)
        assert new not in world.served("google-ultra")
        assert new in world.served("gemini")

    scenario(test, tmp_path)


def test_a_page_that_comes_back_confirms_again(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        new = "gemini-example-5"
        world.fake.documents["/primary/metadata"] = metadata(google=[model(new)])
        page = world.fake.documents["/primary/ultra"] = ultra_page(new)
        _ = await world.check()
        del world.fake.documents["/primary/ultra"]
        _ = await world.check(7 * 24 * 60)
        assert new not in world.served("google-ultra")
        world.fake.documents["/primary/ultra"] = page
        # The list expires again while a check is under way, which starts just before that.
        for early in (timedelta(), timedelta(seconds=1)):
            world.now += timedelta(days=7) - early
            async with open_session() as session:
                checking = asyncio.create_task(world.sources.check_ultra(session))
                await asyncio.sleep(0)
                world.now += early
                world.service.builder.build()
                assert new not in world.served("google-ultra")
                _ = await checking
            # Only a requested build can bring it back, as the deadline has passed.
            _ = await asyncio.wait_for(world.service.builder.step(), 5)
            assert new in world.served("google-ultra")

    scenario(test, tmp_path)


def test_the_client_catalog_does_not_wait_for_the_general_one(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        del world.fake.documents["/primary/general"]
        _ = await world.check()
        assert world.service.builder.publication.general is None
        assert world.service.builder.publication.client is not None

    scenario(test, tmp_path)


def test_a_manual_model_that_the_rules_reject_is_only_listed_as_added(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.configuration = (
            '[[models]]\nsection = "google-ultra"\nid = "gemini-example-5"\nfrom = "google"\n'
        )
        _ = world.restart()
        world.fake.documents["/primary/metadata"] = metadata(google=[model("gemini-example-5")])
        _ = await world.check()
        assert world.served("google-ultra") == ["gemini-official-1", "gemini-example-5"]
        assert ("google-ultra", "gemini-example-5") not in reasons(world)

    scenario(test, tmp_path)


def test_a_future_release_is_added_when_its_day_comes(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        future = model("claude-example-6", "2026-12-03")
        world.fake.documents["/primary/metadata"] = metadata(anthropic=[future])
        _ = await world.check()
        assert world.served("claude") == OFFICIAL
        assert reasons(world)["claude", "claude-example-6"] == "release_date"
        world.now = datetime(2026, 12, 2, tzinfo=UTC)
        _ = await asyncio.wait_for(world.service.builder.step(), 5)
        assert world.served("claude") == [*OFFICIAL, "claude-example-6"]

    scenario(test, tmp_path)


def test_additions_survive_an_outage_and_a_restart(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.fake.documents["/primary/metadata"] = metadata(anthropic=[model("claude-example-6")])
        _ = await world.check()
        before = world.service.builder.publication.general
        broken = cast("dict[str, object]", json.loads(metadata()))
        broken["anthropic"] = None
        world.fake.documents["/primary/metadata"] = json.dumps(broken).encode()
        _ = await world.check()
        assert world.service.builder.publication.general == before
        snapshot = world.sources.metadata.snapshot
        assert snapshot is not None
        assert "anthropic" in snapshot.holds
        assert not current_problems(world.service)
        _ = await world.check(6 * 60 + 1)
        assert current_problems(world.service) == ["metadata_stale"]
        world.fake.documents = {}
        service = world.restart()
        async with service.running():
            after = service.builder.publication.general
        assert after is not None and before is not None
        assert after.body == before.body

    scenario(test, tmp_path)


def test_manual_models(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        world.configuration = """
            [[models]]
            section = "vertex"
            id = "gemini-example-5"
            from = "google"
            [[models]]
            section = "vertex"
            id = "gemini-missing-5"
            from = "google"
            [[models]]
            section = "claude"
            id = "model-a"
            entry = { context_length = 10, max_completion_tokens = 5 }
        """
        _ = world.restart()
        world.fake.documents["/primary/metadata"] = metadata(google=[model("gemini-example-5")])
        _ = await world.check()
        assert world.served("vertex") == [*OFFICIAL, "gemini-example-5"]
        assert reasons(world)["vertex", "gemini-missing-5"] == "not_found"
        assert reasons(world)["claude", "model-a"] == "official"
        assert not current_problems(world.service)

    scenario(test, tmp_path)


def test_a_faulty_addition_costs_only_itself(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        models = [model("claude-example-6"), model("claude-example-7")]
        world.fake.documents["/primary/metadata"] = metadata(anthropic=models)

        def breaking(section: str, record: Record, *args: Official, **origin: Origin) -> Addition:
            addition = build_addition(section, record, *args, **origin)
            bad = record.id == "claude-example-6"
            return structs.replace(addition, entry=Raw(b'{"id": 6}')) if bad else addition

        with patch("gossnab.additions.selection.build_addition", breaking):
            _ = await world.check()
        assert world.served("claude") == [*OFFICIAL, "claude-example-7"]
        assert reasons(world)["claude", "claude-example-6"].startswith("faulty: ")

    scenario(test, tmp_path)


def test_official_data_is_served_whatever_happens_to_additions(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        with patch("gossnab.additions.selection.build_manual", side_effect=ZeroDivisionError):
            world.configuration = (
                '[[models]]\nsection = "claude"\nid = "x"\n'
                "entry = { context_length = 10, max_completion_tokens = 5 }\n"
            )
            _ = world.restart()
            _ = await world.check()
            assert world.served("claude") == OFFICIAL
            assert current_problems(world.service) == ["build_failed"]
            # The next build may work, so a known deadline still counts.
            result = build(world.sources.inputs(world.service.settings, None))
            assert result.deadline == datetime(2026, 12, 2, tzinfo=UTC)
        _ = await world.check()
        assert world.served("claude") == [*OFFICIAL, "x"]
        assert not current_problems(world.service)

    scenario(test, tmp_path)


def test_the_page_is_judged_once_there_is_an_official_catalog(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        async with open_session() as session:
            assert await world.sources.check_ultra(session) < 60
        assert not world.fake.requests

    scenario(test, tmp_path)


def test_check_prints_the_result_and_stores_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    released = date.today().isoformat()

    async def test(world: World) -> None:
        world.fake.documents["/primary/metadata"] = metadata(
            google=[
                model("gemini-example-5", released),
                model("gemini-example-tts", released),
                {"id": "gemini-\x1b[2J\n+ fake"},
                model("gemini-old-tts", "2025-05-20", limit={"context": 8, "output": 16}),
            ]
        )
        settings, table = world.service.settings, world.table
        assert await asyncio.to_thread(check, settings, table)
        assert os.listdir(tmp_path) == []
        world.fake.documents.clear()
        assert not await asyncio.to_thread(check, settings, table)

    scenario(test, tmp_path)
    output = capsys.readouterr().out
    assert f"gemini\n  + gemini-example-5: metadata, released {released}" in output
    assert "  - gemini-example-tts: id_pattern" in output
    assert "general: unexpected HTTP status 500" in output
    # An invalid record with an old date is no news.
    assert "gemini-old-tts" not in output
    assert "  - gemini-\\x1b[2J\\n+ fake: invalid_record" in output


def test_withdrawal_survives_restart_and_applies_only_to_that_section(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        name = "gemini-example-5"
        dated = f"{name}-20261120"
        world.fake.documents["/primary/general"] = general(gemini=[*OFFICIAL, name])
        _ = await world.check()
        world.fake.documents["/primary/general"] = general()
        _ = await world.check()
        # Public metadata may arrive only after the withdrawal.
        world.fake.documents["/primary/metadata"] = metadata(google=[model(name), model(dated)])
        _ = world.restart()
        world.sources.restore()
        _ = await world.check()
        assert world.served("gemini") == OFFICIAL
        assert world.served("aistudio") == [*OFFICIAL, name]
        for alias in (name, dated):
            assert reasons(world)["gemini", alias] == "previously_official"

        world.configuration = f'[[models]]\nsection = "gemini"\nid = "{name}"\nfrom = "google"'
        _ = world.restart()
        world.sources.restore()
        _ = await world.check()
        assert name in world.served("gemini")
        world.fake.documents["/primary/general"] = general(gemini=[name])
        _ = await world.check()
        assert entry(world, "gemini", name) == {"id": name}

    scenario(test, tmp_path)


def test_mirror_losses_wait_for_primary_confirmation_even_after_restart(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        kept, lost = "gemini-kept", "gemini-lost"
        world.fake.documents["/primary/general"] = general(gemini=[*OFFICIAL, kept, lost])
        world.fake.documents["/primary/metadata"] = metadata(google=[model(kept), model(lost)])
        _ = await world.check()
        del world.fake.documents["/primary/general"]
        # Even extreme churn on the mirror must never fill primary withdrawal history.
        world.fake.documents["/mirror/general"] = general(gemini=["x" * (MAX_REMOVED_CHARS + 1)])
        for _ in range(3):
            _ = await world.check()
        world.fake.documents["/mirror/general"] = general()
        _ = await world.check()
        for name in (kept, lost):
            assert "context_length" in entry(world, "gemini", name)

        _ = world.restart()
        world.sources.restore()
        world.fake.documents["/primary/general"] = general(gemini=[*OFFICIAL, kept])
        _ = await world.check()
        assert world.served("gemini") == [*OFFICIAL, kept]
        assert reasons(world)["gemini", lost] == "previously_official"
        assert entry(world, "gemini", kept) == {"id": kept}

    scenario(test, tmp_path)


def test_primary_history_overflow_pauses_only_that_section_across_restart(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        large = "x" * (MAX_REMOVED_CHARS + 1)
        world.fake.documents["/primary/general"] = general(gemini=[large])
        _ = await world.check()
        world.fake.documents["/primary/general"] = general()
        _ = await world.check()
        assert "history_full" in current_problems(world.service)

        _ = world.restart()
        world.sources.restore()
        name = "gemini-example"
        world.fake.documents["/primary/general"] = general(gemini=[large])
        world.fake.documents["/primary/metadata"] = metadata(google=[model(name)])
        _ = await world.check()
        assert reasons(world)["gemini", name] == "history_full"
        assert name in world.served("aistudio")

    scenario(test, tmp_path)


def test_builtin_withdrawal_applies_before_local_history_exists(tmp_path: Path) -> None:
    async def test(world: World) -> None:
        rules = SECTIONS["gemini"].automatic
        assert rules and rules.previously_official
        name = next(iter(rules.previously_official))
        world.fake.documents["/primary/metadata"] = metadata(google=[model(name)])
        _ = await world.check()
        assert reasons(world)["gemini", name] == "previously_official"
        assert name in world.served("aistudio")

    scenario(test, tmp_path)
