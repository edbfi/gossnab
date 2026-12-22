# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import signal
import stat
import subprocess
import sys
lazy from pathlib import Path

import pytest

from gossnab.storage.lock import LOCK, DirectoryError, lock_directory

# Locks the directory, then dies in the middle of a write.
CRASH = """
import os, signal, sys
from pathlib import Path
from gossnab.storage.atomic import replace_file
from gossnab.storage.lock import lock_directory

directory = Path(sys.argv[1])
os.replace = lambda *_: os.kill(os.getpid(), signal.SIGKILL)
with lock_directory(directory):
    replace_file(directory / "file.json", b"new")
"""


def test_sto_6_creates_a_private_directory(tmp_path: Path) -> None:
    directory = tmp_path / "missing" / "gossnab"
    with lock_directory(directory):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        assert [path.name for path in directory.iterdir()] == [LOCK]


def test_sto_6_refuses_a_path_that_cannot_be_a_directory(tmp_path: Path) -> None:
    file = tmp_path / "file"
    file.touch()
    for directory in (file, file / "gossnab"):
        with (
            pytest.raises(DirectoryError, match=f"^{directory} is not writable: "),
            lock_directory(directory),
        ):
            pass


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anywhere")
def test_sto_6_refuses_a_directory_that_is_not_writable(tmp_path: Path) -> None:
    tmp_path.chmod(0o500)
    with (
        pytest.raises(DirectoryError, match=f"^{tmp_path} is not writable: "),
        lock_directory(tmp_path),
    ):
        pass
    # The refusal released the lock.
    tmp_path.chmod(0o700)
    with lock_directory(tmp_path):
        pass


def test_sto_8_only_one_holder_at_a_time(tmp_path: Path) -> None:
    with (
        lock_directory(tmp_path),
        pytest.raises(DirectoryError, match=f"^{tmp_path} is in use by another Gossnab$"),
        lock_directory(tmp_path),
    ):
        pass
    with lock_directory(tmp_path):
        pass


def test_sto_3_sto_8_a_killed_process_leaves_no_lock_and_no_damage(tmp_path: Path) -> None:
    path = tmp_path / "file.json"
    _ = path.write_bytes(b"old")
    process = subprocess.run([sys.executable, "-c", CRASH, tmp_path], check=False)
    assert process.returncode == -signal.SIGKILL
    assert len(list(tmp_path.iterdir())) == 3, "the crash left a temporary file"
    with lock_directory(tmp_path):
        assert set(tmp_path.iterdir()) == {path, tmp_path / LOCK}
        assert path.read_bytes() == b"old"
