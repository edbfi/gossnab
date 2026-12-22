# SPDX-License-Identifier: AGPL-3.0-or-later
import os
lazy from pathlib import Path

import pytest
from litestar.testing import TestClient

from gossnab.web.app import create_app

SOURCE_URL = "https://example.org/fork"


@pytest.fixture(autouse=True)
def configuration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [name for name in os.environ if name.startswith("GOSSNAB_")]:
        monkeypatch.delenv(name)
    file = tmp_path / "gossnab.toml"
    _ = file.write_text(f'[server]\nsource_url = "{SOURCE_URL}"\n')
    monkeypatch.setenv("GOSSNAB_CONFIG", str(file))


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("GET", "/health", 503),
        ("GET", "/status", 200),
        ("POST", "/status", 405),
        ("OPTIONS", "/status", 405),
        ("GET", "/schema", 404),
    ],
)
def test_web_4_and_web_5(method: str, path: str, expected: int) -> None:
    with TestClient(create_app()) as client:
        response = client.request(method, path)
    assert response.status_code == expected
    assert response.headers["content-type"] == "application/json"
    assert response.headers["link"] == f'<{SOURCE_URL}>; rel="source"'
    assert response.headers.get("allow") == ("GET, HEAD" if expected == 405 else None)


@pytest.mark.parametrize("path", ["/health", "/status"])
def test_web_1_head_matches_get(path: str) -> None:
    with TestClient(create_app()) as client:
        get, head = client.get(path), client.head(path)
    assert head.status_code == get.status_code
    assert head.headers == get.headers
    assert int(head.headers["content-length"]) == len(get.content)
