# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import timedelta

import pytest
from msgspec import Raw
from tests.unit.codex.samples import (
    NOW,
    added,
    answered,
    client,
    collect,
    failed,
    published,
    select,
    slugs,
    template,
    without,
)

from gossnab.codex.selection import CodexSelection, Withheld, select_codex
from gossnab.codex.templates import Identifiers
lazy from gossnab.codex.evidence import Evidence

HOUR = timedelta(hours=1)
BOTH = collect(answered("plus", "gpt-example"), answered("pro", "gpt-example"))


def reasons(selection: CodexSelection) -> list[tuple[str, str, str]]:
    return [(r.section, r.id, r.reason) for r in selection.rejections]


def test_8_4_a_confirmed_model_is_in_both_catalogs() -> None:
    selection = select(collect(answered("plus", "gpt-b", "gpt-a"), answered("pro", "gpt-c")))
    assert added(selection) == {"codex-plus": ["gpt-a", "gpt-b"], "codex-pro": ["gpt-c"]}
    assert published(selection) == [template("gpt-a"), template("gpt-b"), template("gpt-c")]
    assert (selection.withheld, selection.rejections) == ((), ())


def test_cdx_19_nothing_without_evidence_or_official_templates() -> None:
    assert select(None) == CodexSelection()
    assert select_codex(BOTH, {}, None, sections={}, manual={}, now=NOW) == CodexSelection()


def test_example_12_the_deadline_is_when_the_first_tier_expires() -> None:
    later = collect(
        failed("plus"), answered("pro", "gpt-example"), previous=BOTH, now=NOW + 5 * HOUR
    )
    just_before = select(later, now=NOW + timedelta(hours=23, minutes=59))
    assert just_before.deadline == NOW + 24 * HOUR
    assert added(just_before) == {"codex-plus": ["gpt-example"], "codex-pro": ["gpt-example"]}
    at_deadline = select(later, now=NOW + 24 * HOUR)
    assert added(at_deadline) == {"codex-pro": ["gpt-example"]}
    assert at_deadline.deadline == NOW + 29 * HOUR
    at_last = select(later, now=NOW + 29 * HOUR)
    assert (added(at_last), slugs(at_last), at_last.deadline) == ({}, [], None)


def test_8_4_the_first_ten_that_can_be_added() -> None:
    many = [f"gpt-{number:02}" for number in range(14)]
    given = [template(many[0], tool_mode=1), *many[1:]]
    selection = select(
        collect(answered("plus", *given)),
        general={"codex-plus": [many[1]]},
        exclude={"codex-plus": {many[2]}},
    )
    assert added(selection) == {"codex-plus": many[3:13]}
    # A template beyond the limit would apply to the model everywhere (CDX-22).
    assert slugs(selection) == many[1:2] + many[3:13]
    assert reasons(selection) == [
        ("codex-plus", many[1], "official"),
        ("codex-plus", many[2], "excluded"),
        ("codex-plus", many[13], "limit"),
    ]


def test_8_4_an_exclusion_applies_to_its_section() -> None:
    selection = select(BOTH, exclude={"codex-plus": {"gpt-example"}})
    assert (added(selection), slugs(selection)) == ({"codex-pro": ["gpt-example"]}, ["gpt-example"])
    both = {name: {"gpt-example"} for name in ("codex-plus", "codex-pro")}
    assert slugs(select(BOTH, exclude=both)) == []


def test_example_19_an_official_template_ends_the_addition() -> None:
    selection = select(BOTH, official=client(template("gpt-official"), template()))
    assert (added(selection), slugs(selection)) == ({}, [])
    assert {reason for _, _, reason in reasons(selection)} == {"official_template"}


def test_example_18_the_template_stays_until_the_official_one_arrives() -> None:
    general = {"codex-plus": ["gpt-example"], "codex-pro": ["gpt-example"]}
    selection = select(BOTH, general=general)
    assert (added(selection), slugs(selection)) == ({}, ["gpt-example"])


@pytest.mark.parametrize(
    ("general", "exclude", "expected"),
    [
        # Official where it is not excluded.
        ({"codex-plus": ["gpt-example"]}, {"codex-pro": {"gpt-example"}}, ["gpt-example"]),
        # Official only where it is excluded.
        ({"codex-plus": ["gpt-example"]}, {n: {"gpt-example"} for n in ("codex-plus", "codex-pro")}, []),
        # Official only in a tier without evidence for it.
        ({"codex-free": ["gpt-example"]}, {n: {"gpt-example"} for n in ("codex-plus", "codex-pro")}, []),
    ],
)  # fmt: skip
def test_cdx_22_when_a_template_without_an_addition_is_published(
    general: dict[str, list[str]], exclude: dict[str, set[str]], expected: list[str]
) -> None:
    assert slugs(select(BOTH, general=general, exclude=exclude)) == expected


MISMATCH = collect(answered("plus", template()), answered("pro", template(priority=1)))
FOUND = collect(answered("plus", template()), identifiers=Identifiers(["gpt-example"]))


@pytest.mark.parametrize(
    ("evidence", "withheld"),
    [
        (collect(answered("plus", without("tool_mode"))), ("gpt-example", "template_incomplete")),
        (collect(answered("plus", template(model_messages={}))), ("gpt-example", "template_incomplete")),
        (MISMATCH, ("gpt-example", "template_mismatch")),
        (FOUND, (None, "identifier_found")),
    ],
)  # fmt: skip
def test_example_20_a_withheld_template_withholds_the_entries(
    evidence: Evidence, withheld: tuple[str | None, str]
) -> None:
    for general in ({}, {"codex-plus": ["gpt-example"]}):
        selection = select(evidence, general=general)
        assert (added(selection), slugs(selection)) == ({}, [])
        assert [(w.id, w.reason) for w in selection.withheld] == [withheld]
    assert "gpt-example" not in repr(select(FOUND))


def test_cdx_11_stored_templates_are_filtered_again() -> None:
    known = client(template("gpt-official", shade="blue"))
    evidence = collect(answered("plus", template(shade="red")), official=known)
    assert "shade" in published(select(evidence, official=known))[0]
    assert "shade" not in published(select(evidence))[0]
    # The new official templates may also lack something that is required.
    bare = client(without("tool_mode") | {"slug": "gpt-official"})
    assert select(evidence, official=bare).withheld == (
        Withheld(id="gpt-example", reason="template_incomplete"),
    )


def test_mrg_2_the_order_of_accounts_and_keys_does_not_matter() -> None:
    accounts = [answered("plus", "gpt-b", "gpt-a"), answered("pro", "gpt-a")]
    turned = [answered("pro", dict(reversed(template("gpt-a").items()))), accounts[0]]
    selections = [select(collect(*given)) for given in (accounts, turned)]
    assert selections[0] == selections[1]
    assert all(isinstance(given, Raw) for given in selections[0].templates)
