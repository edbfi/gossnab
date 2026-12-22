# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import stat
import tempfile
lazy from pathlib import Path

import pytest

from gossnab.storage.atomic import replace_file


def fail(*_: object) -> None:
    raise OSError("synthetic")


def test_sto_3_replaces_the_content_and_leaves_nothing_else(tmp_path: Path) -> None:
    path = tmp_path / "file.json"
    replace_file(path, b"a longer old content")
    replace_file(path, b"new")
    assert path.read_bytes() == b"new"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_sto_3_a_failed_write_keeps_the_old_file(
    step: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "file.json"
    replace_file(path, b"old")
    monkeypatch.setattr(os, step, fail)
    with pytest.raises(OSError, match="synthetic"):
        replace_file(path, b"new")
    assert path.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [path]


def test_sto_3_syncs_the_content_before_the_move_and_the_directory_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "file.json"
    states: list[tuple[bool, bool]] = []
    sync = os.fsync

    def record(descriptor: int) -> None:
        states.append((stat.S_ISDIR(os.fstat(descriptor).st_mode), path.exists()))
        sync(descriptor)

    monkeypatch.setattr(os, "fsync", record)
    replace_file(path, b"new")
    assert states == [(False, False), (True, True)]


def test_sto_5_the_file_is_private_before_it_has_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found: list[tuple[int, int]] = []
    create = tempfile.mkstemp

    def record(*, prefix: str, suffix: str, dir: Path) -> tuple[int, str]:
        descriptor, name = create(prefix=prefix, suffix=suffix, dir=dir)
        status = os.fstat(descriptor)
        found.append((stat.S_IMODE(status.st_mode), status.st_size))
        return descriptor, name

    monkeypatch.setattr(tempfile, "mkstemp", record)
    path = tmp_path / "file.json"
    path.touch(mode=0o644)
    replace_file(path, b"new")
    assert found == [(0o600, 0)]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
