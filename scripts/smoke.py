# SPDX-License-Identifier: AGPL-3.0-or-later
"""Installs the built wheel in a clean environment, starts it, checks it and stops it."""

import http.client
import os
import signal
import socket
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
START_SECONDS = 30
STOP_SECONDS = 10  # ARC-5


def get(port: int, path: str) -> tuple[int, str | None, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.getheader("Link"), response.read()
    finally:
        connection.close()


def wait_until_answering(process: subprocess.Popen[bytes], port: int) -> None:
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        assert process.poll() is None, f"gossnab exited early with status {process.returncode}"
        try:
            _ = get(port, "/status")
        except OSError:
            time.sleep(0.2)
        else:
            return
    raise AssertionError(f"no answer within {START_SECONDS} seconds")


def check_answers(port: int) -> None:
    status, link, _ = get(port, "/status")
    # The image's smoke test relies on this (IMG-4).
    assert status == 200, f"/status answered {status}"
    assert link, "no Link header (WEB-5)"
    status, _, body = get(port, "/health")
    # The network may be down: a service still waiting for its first catalog is healthy enough (CI-4).
    starting = status == 503 and b'"status":"starting"' in body
    assert status == 200 or starting, f"/health answered {status}: {body!r}"


def install(environment: Path, environ: dict[str, str]) -> None:
    """Install the locked dependencies, already cached by `uv sync`, and then the built wheel."""
    # `uv build` keeps the wheels of earlier versions.
    version = subprocess.check_output(["uv", "version", "--short"], cwd=ROOT, text=True).strip()
    wheel = ROOT / "dist" / f"gossnab-{version}-py3-none-any.whl"
    sync = ["uv", "sync", "--quiet", "--locked", "--offline", "--no-dev", "--no-install-project"]
    target = {"UV_PROJECT_ENVIRONMENT": str(environment)}
    _ = subprocess.run(sync, cwd=ROOT, env=environ | target, check=True)
    add = ["uv", "pip", "install", "--quiet", "--offline", "--no-deps"]
    _ = subprocess.run([*add, "--python", environment, wheel], env=environ, check=True)


def main() -> None:
    environ = {
        name: value
        for name, value in os.environ.items()
        if name != "VIRTUAL_ENV" and not name.startswith("GOSSNAB_")
    }
    with socket.create_server(("127.0.0.1", 0)) as probe:
        _, port = cast("tuple[str, int]", probe.getsockname())
    with tempfile.TemporaryDirectory() as scratch:
        environment = Path(scratch) / "venv"
        install(environment, environ)
        environ |= {
            "GOSSNAB_HOST": "127.0.0.1",
            "GOSSNAB_PORT": str(port),
            "GOSSNAB_DATA_DIR": str(Path(scratch) / "data"),
        }
        command = [environment / "bin" / "gossnab", "serve"]
        # Its own process group, so that a failure cannot leave the worker running.
        process = subprocess.Popen(command, cwd=scratch, env=environ, process_group=0)
        try:
            wait_until_answering(process, port)
            check_answers(port)
            process.send_signal(signal.SIGTERM)
            stopped = process.wait(timeout=STOP_SECONDS)
            assert stopped == 0, f"gossnab stopped with status {stopped}"
        finally:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            _ = process.wait()
    print("smoke: OK")


if __name__ == "__main__":
    main()
