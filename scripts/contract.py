# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks that a real CPA accepts Gossnab's catalogs and lists the added models (CI-5)."""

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

IMAGE = "eceasy/cli-proxy-api:latest"
GOSSNAB_PORT = 18318
CPA_PORT = 18317
GOSSNAB = f"http://127.0.0.1:{GOSSNAB_PORT}"
CPA = f"http://127.0.0.1:{CPA_PORT}"
START_SECONDS = 60
# Nothing here is a real key: CPA lists models for a credential without trying it.
THROWAWAY = "throwaway"

# One model of our own per section, so that the check does not depend on what is new this week.
SECTIONS = {"gemini": "gemini-contract-5", "claude": "claude-contract-5"}
GOSSNAB_CONFIG = "".join(
    f'[[models]]\nsection = "{section}"\nid = "{model}"\n'
    + "entry = { context_length = 1000, max_completion_tokens = 100 }\n"
    for section, model in SECTIONS.items()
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


def request(url: str, method: str = "GET") -> dict[str, object]:
    headers = {"Authorization": f"Bearer {THROWAWAY}"}
    message = urllib.request.Request(url, method=method, headers=headers)
    with cast("HTTPResponse", urllib.request.urlopen(message, timeout=30)) as response:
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
            time.sleep(3)  # the build waits 2 seconds for more changes (ARC-2)
            return
        assert time.monotonic() < deadline, f"models.dev: {sources['models-dev']}"
        time.sleep(0.5)


def compare() -> None:
    # Read first: a model that is added after CPA has refreshed would look missing.
    status = request(f"{GOSSNAB}/status")
    result = request(f"{CPA}/v8/management/models/refresh", "POST")
    catalogs = cast("dict[str, dict[str, object]]", result["catalogs"])
    for name in ("catalog", "codex-catalog"):
        assert catalogs[name]["refreshed"], f"CPA refused {name}: {catalogs[name]}"

    added = {
        model["id"]
        for model in cast("list[dict[str, str]]", status["added"])
        if model["section"] in SECTIONS
    }
    listed = {
        model["id"] for model in cast("list[dict[str, str]]", request(f"{CPA}/v1/models")["data"])
    }
    assert added >= set(SECTIONS.values()), f"Gossnab did not add its own models: {added}"
    assert not added - listed, f"CPA does not list {sorted(added - listed)}"
    print(f"contract: CPA lists {len(listed)} models, with all {len(added)} additions:")
    print("\n".join(f"  {model}" for model in sorted(added)))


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
            wait_for(f"{CPA}/v1/models")
            compare()
        finally:
            _ = subprocess.run(["docker", "rm", "--force", name], check=False, capture_output=True)
            gossnab.terminate()
            _ = gossnab.wait(timeout=15)


if __name__ == "__main__":
    main()
