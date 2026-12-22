# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from gossnab.config.urls import check_cpa_url


@pytest.mark.parametrize(
    "url",
    [
        "http://cpa:8317",
        "http://127.0.0.1:8317/prefix",
        "http://[::1]:8317",
        "http://[fd00::1]",
        "http://100.64.0.1",
        "http://CPA.Home.Arpa",
        "https://cpa.example.org",
        "https://xn--strae-oqa.de",
    ],
)
def test_cfg_5_accepts(url: str) -> None:
    assert check_cpa_url(url + "/") == url


@pytest.mark.parametrize(
    "url",
    [
        "ftp://cpa",
        "http://",
        "http://cpa.example.org",
        "http://8.8.8.8",
        "http://134744072",  # resolvers read this as 8.8.8.8
        "http://0x08080808",
        "http://[::ffff:8.8.8.8]",
        "http://user@cpa",
        "http://cpa/?a=1",
        "http://cpa/#a",
        "http://cpa:99999",
        "http://[v1.example.lan]",  # aiohttp would look this name up
        "https://a..example.org",
        "http://example.org\\.lan",
        "http://cpa\n.example.org",
    ],
)
def test_cfg_5_rejects(url: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        _ = check_cpa_url(url)


@pytest.mark.parametrize("url", ["http://cpa:hunter2", "http://admin:hunter2/x@cpa"])
def test_a_misplaced_secret_is_not_repeated(url: str) -> None:
    with pytest.raises(ValueError, match=r"valid host and port") as error:
        _ = check_cpa_url(url)
    assert "hunter2" not in str(error.value)
