# SPDX-License-Identifier: AGPL-3.0-or-later
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import cast
lazy from collections.abc import Generator

import pytest

from gossnab.service.logs import FILE


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as probe:
        _, port = cast("tuple[str, int]", probe.getsockname())
    return port


def kill(process: subprocess.Popen[bytes]) -> bytes:
    """End the whole process group, as a surviving worker would keep the pipe open."""
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    # With a timeout, a second call is harmless.
    _, log = process.communicate(timeout=10)
    return log


@contextmanager
def running(config: Path) -> Generator[subprocess.Popen[bytes]]:
    environ = {name: text for name, text in os.environ.items() if not name.startswith("GOSSNAB_")}
    environ["GOSSNAB_CONFIG"] = "/nonexistent"  # --config wins
    command = [sys.executable, "-m", "gossnab", "serve", "--config", config.name]
    process = subprocess.Popen(
        command, cwd=config.parent, env=environ, process_group=0, stderr=subprocess.PIPE
    )
    try:
        yield process
    finally:
        _ = kill(process)


def link_header(process: subprocess.Popen[bytes], port: int) -> str | None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and process.poll() is None:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request("GET", "/status")
            return connection.getresponse().getheader("Link")
        except OSError:
            time.sleep(0.1)
        finally:
            connection.close()
    raise AssertionError(f"the service did not answer: {kill(process).decode()}")


needs_proc = pytest.mark.skipif(sys.platform != "linux", reason="finds the worker through /proc")


def workers(process: subprocess.Popen[bytes]) -> list[int]:
    children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
    return [
        int(pid) for pid in children if b"spawn_main" in Path(f"/proc/{pid}/cmdline").read_bytes()
    ]


@pytest.fixture
def port() -> int:
    return free_port()


@pytest.fixture
def config(tmp_path: Path, port: int) -> Path:
    file = tmp_path / "own.toml"
    _ = file.write_text(
        f'[server]\nport = {port}\nsource_url = "https://example.org/fork"\n'
        + f'[storage]\ndirectory = "{tmp_path}"\n[log]\nformat = "json"\n'
    )
    return file


def test_the_worker_uses_the_given_file(config: Path, port: int) -> None:
    with running(config) as process:
        assert link_header(process, port) == '<https://example.org/fork>; rel="source"'
        process.send_signal(signal.SIGTERM)
        _, log = process.communicate(timeout=10)
        assert process.returncode == 0
    lines = [cast("dict[str, str]", json.loads(line)) for line in log.splitlines()]
    assert {"time", "level", "logger", "message"} <= lines[0].keys()


@needs_proc
def test_a_dead_worker_ends_the_process(config: Path, port: int) -> None:
    with running(config) as process:
        _ = link_header(process, port)
        [worker] = workers(process)
        os.kill(worker, signal.SIGKILL)
        assert process.wait(timeout=10) != 0


@needs_proc
def test_sighup_is_ignored(config: Path, port: int) -> None:
    with running(config) as process:
        _ = link_header(process, port)
        before = workers(process)
        os.killpg(process.pid, signal.SIGHUP)  # as a closing terminal does
        time.sleep(0.5)  # Granian would react at once
        assert workers(process) == before


def test_configuration_errors_exit_before_the_server_starts(config: Path) -> None:
    _ = config.write_text("[server]\nport = 0\n")
    with running(config) as process:
        _, errors = process.communicate(timeout=30)
        # Only the command itself writes this; a failing worker would also exit with 1.
        assert errors.startswith(b"gossnab: server.port: ")
        assert process.returncode == 1


def test_requests_are_logged_without_path_and_address(config: Path, port: int) -> None:
    _ = config.write_text(config.read_text() + 'level = "trace"\n')
    with running(config) as process:
        _ = link_header(process, port)
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", "/someone@example.com")
        assert connection.getresponse().status == 404
        connection.close()
        process.send_signal(signal.SIGTERM)
        _, errors = process.communicate(timeout=10)
    for log in (errors.decode(), (config.parent / FILE).read_text()):
        assert "status 404" in log
        assert "someone" not in log
        assert "127.0.0.1 " not in log
