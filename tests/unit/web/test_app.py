# SPDX-License-Identifier: AGPL-3.0-or-later
import os
from datetime import UTC, datetime
from hashlib import sha256
lazy from collections.abc import Generator
lazy from pathlib import Path

import pytest
from litestar.testing import TestClient
lazy from litestar import Litestar

from gossnab.config.load import load_settings
from gossnab.service.lifecycle import Service
from gossnab.service.publication import Publication, renew
from gossnab.service.sources import Table
from gossnab.sources.table import Source
from gossnab.web.app import create_app

SOURCE_URL = "https://example.org/fork"
CATALOG = b'{ "claude": [] }'


@pytest.fixture
def service(tmp_path: Path) -> Service:
    # Nothing listens there, so the service keeps what a test publishes.
    nowhere = Source(name="x", url="http://127.0.0.1:9", interval=300, deadline=5, max_bytes=1)
    table = Table(
        general=nowhere, client=nowhere, metadata=nowhere, ultra=nowhere, codex_version=nowhere
    )
    return Service(load_settings({"GOSSNAB_DATA_DIR": str(tmp_path / "data")}), table=table)


@pytest.fixture
def http(
    service: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient[Litestar]]:
    for name in [name for name in os.environ if name.startswith("GOSSNAB_")]:
        monkeypatch.delenv(name)
    file = tmp_path / "gossnab.toml"
    _ = file.write_text(f'[server]\nsource_url = "{SOURCE_URL}"\n')
    monkeypatch.setenv("GOSSNAB_CONFIG", str(file))
    with TestClient(create_app(service)) as client:
        yield client


def publish(service: Service) -> None:
    document = renew(None, CATALOG, datetime.now(UTC))
    service.builder.publication = Publication(general=document, client=document)


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("GET", "/models.json", 503),
        ("GET", "/codex_client_models.json", 503),
        ("GET", "/health", 503),
        ("GET", "/status", 200),
        ("POST", "/status", 405),
        ("OPTIONS", "/status", 405),
        ("GET", "/schema", 404),
    ],
)
def test_every_answer_is_json_with_a_source_link(
    http: TestClient[Litestar], method: str, path: str, expected: int
) -> None:
    response = http.request(method, path)
    assert response.status_code == expected
    assert response.headers["content-type"] == "application/json"
    assert response.headers["link"] == f'<{SOURCE_URL}>; rel="source"'
    assert response.headers.get("allow") == ("GET, HEAD" if expected == 405 else None)


@pytest.mark.parametrize("path", ["/models.json", "/codex_client_models.json", "/health"])
def test_head_matches_get(http: TestClient[Litestar], service: Service, path: str) -> None:
    publish(service)
    get, head = http.get(path), http.head(path)
    assert (head.status_code, head.headers) == (get.status_code, get.headers)
    assert int(head.headers["content-length"]) == len(get.content)


@pytest.mark.parametrize("path", ["/models.json", "/codex_client_models.json"])
def test_catalogs(http: TestClient[Litestar], service: Service, path: str) -> None:
    publish(service)
    etag = f'"{sha256(CATALOG).hexdigest()}"'
    # CPA treats 304 as an error, so a validator changes nothing.
    response = http.get(path, headers={"If-None-Match": etag})
    assert response.status_code == 200
    assert response.content == CATALOG
    assert response.headers["etag"] == etag
    assert response.headers["cache-control"] == "no-cache"


def test_health_follows_the_general_catalog(http: TestClient[Litestar], service: Service) -> None:
    starting = b'{"status":"starting","general":false,"client":false,"problems":[]}'
    assert http.get("/health").content == starting
    publish(service)
    ready = b'{"status":"ok","general":true,"client":true,"problems":[]}'
    assert http.get("/health").content == ready
    service.sources.general.saver.failed = True
    degraded = http.get("/health")
    assert (degraded.status_code, degraded.json()["status"]) == (200, "degraded")
