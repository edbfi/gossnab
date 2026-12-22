# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from datetime import timedelta

import msgspec
import pytest
from msgspec import structs
from tests.unit.codex.samples import (
    NOW,
    answered,
    client,
    collect,
    failed,
    relayed,
    select,
    slugs,
    template,
    without,
)

from gossnab.codex.evidence import Evidence, live_tiers, read_answer, without_future
from gossnab.codex.templates import Identifiers
lazy from gossnab.codex.evidence import Outcome

HOUR = timedelta(hours=1)


def models(evidence: Evidence, section: str = "codex-plus") -> tuple[str, ...] | None:
    tier = evidence.tiers.get(section)
    return None if tier is None else tier.models


@pytest.mark.parametrize(
    "change",
    [
        {"visibility": "hide"},
        {"visibility": None},
        {"available_in_plans": ["pro"]},
        {"available_in_plans": "plus"},
        {"available_in_plans": None},
        {"allow_only_codex_cloud_agent_orchestrator": True},
        {"allow_only_chatgpt_workspace_executor": True},
        {"allow_only_chatgpt_workspace_executor": "yes"},
        {"context_window": 3000},
        {"supported_reasoning_levels": []},
        *({"slug": slug} for slug in ("GPT-example", "gpt example", "gpt--x", "-gpt", "gpt\n", "")),
        {"slug": "gpt-official"},
    ],
)
def test_an_account_does_not_confirm(change: dict[str, object]) -> None:
    evidence = collect(answered("plus", template(**change), "gpt-other"))
    assert models(evidence) == ("gpt-other",)
    assert list(evidence.models) == ["gpt-other"]


def test_an_account_confirms() -> None:
    falsy = {
        "allow_only_codex_cloud_agent_orchestrator": False,
        "allow_only_chatgpt_workspace_executor": None,
    }
    given = template(available_in_plans=[1, " PLUS"], **falsy)
    assert models(collect(answered("Plus", given))) == ("gpt-example",)
    # An incomplete template is only withheld by the build.
    assert models(collect(answered("plus", without("tool_mode")))) == ("gpt-example",)


def test_a_repeated_slug_is_confirmed_by_all_its_templates() -> None:
    assert models(collect(answered("plus", template(), template(visibility="hide")))) == ()


def test_every_account_of_a_tier_must_confirm() -> None:
    evidence = collect(answered("plus", "gpt-example"), answered("plus"), answered("pro", "gpt-x"))
    assert (models(evidence), models(evidence, "codex-pro")) == ((), ("gpt-x",))


def test_a_tier_without_accounts_has_no_evidence() -> None:
    first = collect(answered("plus", "gpt-example"), answered("pro", "gpt-example"))
    second = collect(answered("pro", "gpt-example"), previous=first, now=NOW + HOUR)
    assert models(first) == ("gpt-example",)
    assert models(second) is None


def test_a_complete_pass_replaces_the_evidence() -> None:
    first = collect(answered("plus", "gpt-a", "gpt-b"))
    second = collect(answered("plus", "gpt-c", "gpt-b"), previous=first, now=NOW + HOUR)
    assert models(second) == ("gpt-b", "gpt-c")
    assert second.tiers["codex-plus"].completed == NOW + HOUR
    assert list(second.models) == ["gpt-b", "gpt-c"]


def test_an_incomplete_pass_only_takes_away() -> None:
    first = collect(answered("plus", "gpt-a", "gpt-b"))
    second = collect(
        answered("plus", "gpt-b", "gpt-c"), failed("plus"), previous=first, now=NOW + HOUR
    )
    assert models(second) == ("gpt-b",)
    assert second.tiers["codex-plus"].completed == NOW
    assert models(collect(answered("plus", "gpt-a"), failed("plus"))) is None


def test_evidence_expires_after_the_last_complete_pass() -> None:
    evidence = collect(answered("plus", "gpt-example"))
    for hours in range(1, 48):
        now = NOW + hours * HOUR
        evidence = collect(failed("plus"), previous=evidence, now=now)
        # A restart in between makes no difference.
        evidence = msgspec.json.decode(msgspec.json.encode(evidence), type=Evidence)
        assert ("codex-plus" in live_tiers(evidence, now)) == (hours < 24)
        # Expired evidence is not kept either.
        assert bool(evidence.models) == (hours < 24)


def test_a_new_template_counts_once_every_tier_with_the_model_is_complete() -> None:
    new = template(priority=2)
    first = collect(answered("plus", template(priority=1)), answered("pro", template(priority=1)))
    passes = [
        ((failed("plus"), answered("pro", new)), 1),
        ((failed("plus"), failed("pro")), 1),
        # The free tier does not have the model.
        ((answered("plus", new), answered("pro", new), failed("free")), 2),
    ]
    evidence = first
    for hours, (outcomes, priority) in enumerate(passes, start=1):
        evidence = collect(*outcomes, previous=evidence, now=NOW + hours * HOUR)
        stored = evidence.models["gpt-example"].template
        assert stored is not None
        assert stored["priority"] == priority


@pytest.mark.parametrize("other", ["plus", "pro"])
def test_a_mismatch_ends_when_all_agree_or_after_24_hours(other: str) -> None:
    mine, theirs = template(description="for A"), template(description="for B")
    if other == "pro":
        theirs["visibility"] = "hide"  # returned, but not confirmed
    evidence = collect(answered("plus", mine), answered(other, theirs))
    passes: list[tuple[int, tuple[Outcome, ...], bool]] = [
        (1, (answered("plus", mine), failed(other)), False),
        # It is not forgotten when the model disappears for a while.
        (2, (answered("plus"), failed(other)), False),
        (3, (answered("plus", mine), failed("free")), False),
        (24, (answered("plus", mine), failed("free")), True),
    ]
    for hours, outcomes, published in passes:
        evidence = collect(*outcomes, previous=evidence, now=NOW + hours * HOUR)
        model = evidence.models.get("gpt-example")
        assert (model is not None and model.template is not None) == published
    again = collect(answered("plus", mine), answered(other, theirs))
    agreeing = collect(
        answered("plus", mine), answered(other, mine), previous=again, now=NOW + HOUR
    )
    assert agreeing.models["gpt-example"].template is not None
    assert not agreeing.disagreed


@pytest.mark.parametrize(
    "first",
    [
        # Hidden for both, so no tier has the model yet.
        (
            answered("plus", template(visibility="hide", description="for A")),
            answered("pro", template(visibility="hide", description="for B")),
        ),
        # Confirmed by one, but its tier is incomplete.
        (
            answered("plus", template()),
            failed("plus"),
            answered("pro", template(visibility="hide")),
        ),
        # Withheld for another reason in the same pass.
        (answered("plus", template(description="anna@example.org")), answered("pro", template())),
    ],
)
def test_a_difference_is_remembered_whatever_else_holds_the_model(
    first: tuple[Outcome, ...],
) -> None:
    anna = Identifiers(["anna@example.org"])
    before = collect(*first, identifiers=anna)
    after = collect(
        failed("plus"),
        answered("pro", template()),
        previous=before,
        identifiers=anna,
        now=NOW + HOUR,
    )
    assert models(after, "codex-pro") == ("gpt-example",)
    assert after.models["gpt-example"].template is None


def test_a_difference_is_not_settled_by_an_answer_without_the_model() -> None:
    differing = answered("plus", template(description="A")), answered("pro", template())
    first = collect(*differing)
    second = collect(answered("plus"), answered("pro"), previous=first, now=NOW + HOUR)
    third = collect(
        failed("plus"), answered("pro", template()), previous=second, now=NOW + 2 * HOUR
    )
    assert third.disagreed == {"gpt-example": NOW}


def test_the_report_stays_until_a_complete_pass() -> None:
    first = collect(
        answered("plus", template(description="Ask someone@example.com")), identifiers=SECRET
    )
    second = collect(failed("plus"), previous=first, identifiers=SECRET, now=NOW + HOUR)
    third = collect(answered("plus"), previous=second, identifiers=SECRET, now=NOW + 2 * HOUR)
    assert [e.identifier_found for e in (first, second, third)] == [True, True, False]


@pytest.mark.parametrize("silent", ["plus", "pro"])
def test_a_difference_between_answers_counts_although_another_is_silent(silent: str) -> None:
    mine, theirs = template(description="for A"), template(description="for B")
    first = collect(*[answered("plus", mine)] * 2, answered("pro", mine))
    second = collect(
        answered("plus", mine),
        answered("pro", theirs),
        failed(silent),
        previous=first,
        now=NOW + HOUR,
    )
    assert second.models["gpt-example"].template is None


def test_a_clock_that_ran_ahead_does_not_lengthen_the_24_hours() -> None:
    ahead = collect(answered("plus", "gpt-example"), now=NOW + 720 * HOUR)
    kept = collect(failed("plus"), previous=ahead, now=NOW)
    for evidence in (kept, without_future(ahead, NOW)):
        assert "codex-plus" in live_tiers(evidence, NOW)
        assert "codex-plus" not in live_tiers(evidence, NOW + 24 * HOUR)


def test_accounts_of_other_tiers_that_do_not_confirm_must_agree_too() -> None:
    hidden = template(available_in_plans=["plus"], priority=1)
    evidence = collect(answered("plus", template()), answered("pro", hidden))
    assert models(evidence, "codex-pro") == ()
    assert evidence.models["gpt-example"].template is None


@pytest.mark.parametrize(
    ("limits", "expected"),
    [
        ([500, 500], 500),
        ([500, None], 500),
        ([1000], 1000),
        ([500, 600], None),
        ([500, "500"], None),
        ([1001], None),
        ([0], None),
        ([True], None),
        ([5.0], None),
        ([[5]], None),
        ([None], None),
    ],
)
def test_output_limit(limits: list[object], expected: int | None) -> None:
    evidence = collect(*(answered("plus", template(max_output_tokens=limit)) for limit in limits))
    model = evidence.models["gpt-example"]
    assert model.max_output_tokens == expected
    # It is no official field, so it stays out of the template.
    assert model.template is not None
    assert "max_output_tokens" not in model.template


SECRET = Identifiers(["someone@example.com"])


@pytest.mark.parametrize(
    "change",
    [
        {"display_name": "For Someone@Example.com"},
        # Before the filter, which would have removed it.
        {"unknown": {"someone@example.com": 1}},
    ],
)
def test_a_model_with_an_identifier_is_withheld_everywhere(
    change: dict[str, object],
) -> None:
    first = collect(answered("plus", "gpt-example"), answered("pro", "gpt-example"))
    second = collect(
        failed("plus"),
        answered("pro", template(**change), "gpt-other"),
        previous=first,
        identifiers=SECRET,
        now=NOW + HOUR,
    )
    assert (models(second), models(second, "codex-pro")) == ((), ("gpt-other",))
    assert second.identifier_found
    stored = msgspec.json.encode(second).lower()
    assert b"someone" not in stored
    assert b"gpt-example" not in stored


def test_a_slug_can_be_an_identifier() -> None:
    evidence = collect(answered("plus", "gpt-someone"), identifiers=Identifiers(["gpt-someone"]))
    assert (models(evidence), evidence.identifier_found) == ((), True)


def test_kept_templates_are_searched_for_new_credentials() -> None:
    first = collect(answered("plus", template(description="Ask someone@example.com")))
    second = collect(failed("plus"), previous=first, identifiers=SECRET, now=NOW + HOUR)
    assert (models(second), second.models, second.identifier_found) == ((), {}, True)


def test_models_that_are_not_confirmed_are_not_reported() -> None:
    hidden = template(visibility="hide", description="someone@example.com")
    assert not collect(answered("plus", hidden), identifiers=SECRET).identifier_found


def test_a_model_with_an_official_template_is_no_evidence() -> None:
    official = client(template("gpt-5.5"))
    evidence = collect(answered("plus", "gpt-5.5"), official=official)
    assert (models(evidence), slugs(select(evidence, official=official))) == ((), [])


def test_an_answer_is_a_list_of_models() -> None:
    assert read_answer(relayed('{"models": []}')) == {}
    # One bad record costs only itself.
    models = [None, 1, {}, {"slug": 5}, {"slug": "gpt-a"}]
    assert list(read_answer(relayed(json.dumps({"models": models})))) == ["gpt-a"]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"[]",
        b'{"models": []}',
        b'{"status_code": "secret-7", "body": "{}"}',
        b'{"status_code": 200, "body": {"models": []}}',
        relayed(""),
        relayed("[]"),
        relayed("{}"),
        relayed('{"models": {"secret-7": 1}}'),
        relayed('{"detail": "secret-7"'),
        relayed("[" * 200_000),
    ],
)
def test_anything_else_is_an_error_that_quotes_nothing(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"^the answer is not a list of models\Z"):
        _ = read_answer(data)


@pytest.mark.parametrize("status", [401, 403, 500, 204])
def test_another_status_makes_an_account_incomplete(status: int) -> None:
    with pytest.raises(ValueError, match=rf"^the service answered with status {status}\Z"):
        _ = read_answer(relayed('{"models": []}', status))


def test_an_outcome_shows_no_content() -> None:
    outcome = answered("plus", template(description="someone@example.com"))
    assert "someone" not in repr(outcome)


def test_a_stored_time_in_the_future_does_not_delay_the_next_pass() -> None:
    ahead = structs.replace(collect(answered("plus", "gpt-example")), asked=NOW + HOUR)
    assert without_future(ahead, NOW).asked is None
    assert without_future(ahead, NOW + HOUR).asked == NOW + HOUR
