# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks that a real CPA accepts Gossnab's catalogs and lists the added models."""

import asyncio
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import cast
lazy from http.client import HTTPResponse

import msgspec

from gossnab.config.settings import Cpa, Secret
from gossnab.cpa.client import Management, list_models
from gossnab.cpa.reload import reload
from gossnab.net.fetch import FetchError, open_session
lazy from gossnab.catalog.general import NativeCapabilities
lazy from gossnab.net.fetch import Session

IMAGE = "eceasy/cli-proxy-api:latest"
GOSSNAB_PORT = 18318
CPA_PORT = 18317
GOSSNAB = f"http://127.0.0.1:{GOSSNAB_PORT}"
CPA = f"http://127.0.0.1:{CPA_PORT}"
START_SECONDS = 60
# Nothing here is a real key: CPA lists models for a credential without trying it.
THROWAWAY = "throwaway"

# Include an unfamiliar ID and all three search states. CPA currently suppresses Gemini search.
MODELS = {
    "gemini-contract-5": ("gemini", True),
    "nova-contract-5": ("claude", True),
    "claude-contract-5": ("claude", False),
    "claude-contract-6": ("claude", None),
}
GOSSNAB_CONFIG = "".join(
    f'[[models]]\nsection = "{section}"\nid = "{model}"\n'
    + "[models.entry]\ncontext_length = 1000\nmax_completion_tokens = 100\n"
    + ("" if search is None else f"native_capabilities.web_search = {str(search).lower()}\n")
    for model, (section, search) in MODELS.items()
)
CPA_CONFIG = f"""
config-version: 8
server: {{ host: "127.0.0.1", port: {CPA_PORT} }}
management: {{ secret-key: "{THROWAWAY}", disable-control-panel: true }}
access: {{ api-keys: ["{THROWAWAY}"] }}
models:
  catalog: "{GOSSNAB}/models.json"
  codex-catalog: "{GOSSNAB}/codex_client_models.json"
api-keys:
  gemini: [{{ keys: [{{ api-key: "{THROWAWAY}" }}] }}]
  claude: [{{ keys: [{{ api-key: "{THROWAWAY}" }}] }}]
"""


def request(url: str) -> dict[str, object]:
    with cast("HTTPResponse", urllib.request.urlopen(url, timeout=30)) as response:
        return cast("dict[str, object]", json.loads(response.read()))


def wait_for(url: str) -> None:
    deadline = time.monotonic() + START_SECONDS
    while True:
        try:
            _ = request(url)
        except urllib.error.URLError, ConnectionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)
        else:
            return


def wait_for_metadata() -> None:
    """Wait until models.dev has been read, as the check would prove little without it."""
    deadline = time.monotonic() + START_SECONDS
    while True:
        sources = cast("dict[str, dict[str, object]]", request(f"{GOSSNAB}/status")["sources"])
        if sources["models-dev"]["state"] == "ok":
            time.sleep(3)  # the build waits 2 seconds for more changes
            return
        assert time.monotonic() < deadline, f"models.dev: {sources['models-dev']}"
        time.sleep(0.5)


class ClientModel(msgspec.Struct):
    slug: str
    cpa_capabilities: NativeCapabilities | None = None


async def models(session: Session, *, capabilities: bool = False) -> bytes:
    result = await list_models(session, CPA, Secret(THROWAWAY), capabilities=capabilities)
    if result.status >= 500:
        raise FetchError(f"CPA returned HTTP {result.status}")
    assert result.status == 200, f"CPA model listing failed with HTTP {result.status}"
    return result.body


async def compare(session: Session) -> None:
    deadline = time.monotonic() + START_SECONDS
    while True:
        try:
            _ = await models(session)
        except FetchError:
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(0.5)
        else:
            break

    # Read first: a model added after CPA refreshes would look missing.
    status = request(f"{GOSSNAB}/status")
    management = Management(Cpa(url=CPA, key=Secret(THROWAWAY)), time.monotonic)
    async with management.group(session) as calls:
        result = await reload(calls, client_catalog=True)
    assert result.problem is None, result.error
    added = {
        model["id"]
        for model in cast("list[dict[str, str]]", status["added"])
        if model["section"] in {"gemini", "claude"}
    }
    listing = cast("dict[str, list[dict[str, str]]]", json.loads(await models(session)))
    listed = {model["id"] for model in listing["data"]}
    assert added >= MODELS.keys(), f"Gossnab did not add its own models: {added}"
    assert not added - listed, f"CPA does not list {sorted(added - listed)}"
    projection = msgspec.json.decode(
        await models(session, capabilities=True), type=dict[str, msgspec.Raw]
    )
    clients = msgspec.json.decode(projection["models"], type=list[ClientModel])
    search = {m.slug: m.cpa_capabilities and m.cpa_capabilities.web_search for m in clients}
    for model, (section, value) in MODELS.items():
        expected = False if section == "gemini" else value
        assert search[model] is expected, (
            f"{model} search changed from {expected} to {search[model]}"
        )
    print(f"contract: CPA lists {len(listed)} models, with all {len(added)} additions:")
    print("\n".join(f"  {model}" for model in sorted(added)))


async def check_cpa() -> None:
    async with open_session() as session:
        await compare(session)


def main() -> None:
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(scratch)
        _ = (directory / "gossnab.toml").write_text(GOSSNAB_CONFIG)
        _ = (directory / "cpa.yaml").write_text(CPA_CONFIG)
        environ = {k: v for k, v in os.environ.items() if not k.startswith("GOSSNAB_")} | {
            "GOSSNAB_CONFIG": str(directory / "gossnab.toml"),
            "GOSSNAB_DATA_DIR": str(directory / "data"),
            "GOSSNAB_PORT": str(GOSSNAB_PORT),
        }
        volume = f"{directory / 'cpa.yaml'}:/CLIProxyAPI/config.yaml"
        name = f"gossnab-contract-{os.getpid()}"
        cpa = ["docker", "run", "--rm", "--detach", "--name", name, "--network", "host"]
        gossnab = subprocess.Popen(["gossnab", "serve"], env=environ)
        try:
            wait_for(f"{GOSSNAB}/models.json")
            wait_for(f"{GOSSNAB}/codex_client_models.json")
            wait_for_metadata()
            _ = subprocess.run([*cpa, "--volume", volume, IMAGE], check=True)
            asyncio.run(check_cpa())
        finally:
            _ = subprocess.run(["docker", "rm", "--force", name], check=False, capture_output=True)
            gossnab.terminate()
            _ = gossnab.wait(timeout=15)


if __name__ == "__main__":
    main()
