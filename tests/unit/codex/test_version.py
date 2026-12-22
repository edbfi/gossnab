# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from tests.unit.codex.samples import client, template

from gossnab.codex.version import choose_version

VERSIONS = ("0.98.0", "0.177.0", "0.200", "0.300.0-beta", "9" * 5000 + ".0.0", "٣.0.0")
OFFICIAL = client(*(template(f"m-{i}", minimal_client_version=v) for i, v in enumerate(VERSIONS)))


@pytest.mark.parametrize(
    ("configured", "npm", "expected"),
    [
        ("0.1.2", "0.179.0", "0.1.2"),
        ("auto", "0.179.0", "0.179.0"),
        # CDX-14: only plain numbers go into a URL and headers.
        ("auto", "0.179.0-alpha.1", "0.177.0"),
        ("auto", "0.179.0\n", "0.177.0"),
        ("auto", "0.179", "0.177.0"),
        ("auto", None, "0.177.0"),
    ],
)
def test_cdx_13_the_version_comes_from_the_first_source(
    configured: str, npm: str | None, expected: str
) -> None:
    assert choose_version(configured, npm, OFFICIAL) == expected


def test_cdx_14_there_may_be_no_usable_version() -> None:
    assert choose_version("auto", None, client(template(minimal_client_version="new"))) is None
