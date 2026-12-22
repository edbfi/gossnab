# SPDX-License-Identifier: AGPL-3.0-or-later
"""Replaces files so that a crash leaves either the old or the new content (STO-3, STO-5)."""

import os
import tempfile
from contextlib import suppress
from pathlib import Path

PREFIX = ".gossnab-"
SUFFIX = ".tmp"


def replace_file(path: Path, data: bytes) -> None:
    """Write the file, or raise OSError. The old content stays unless the new is complete."""
    # mkstemp creates the file with mode 0600.
    descriptor, name = tempfile.mkstemp(prefix=PREFIX, suffix=SUFFIX, dir=path.parent)
    temporary = Path(name)
    try:
        with open(descriptor, "wb") as file:
            _ = file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        with suppress(OSError):
            temporary.unlink()
        raise
    _sync_directory(path.parent)


def remove_leftovers(directory: Path) -> None:
    """Delete what interrupted writes left behind. No write may be running."""
    for path in directory.glob(f"{PREFIX}*{SUFFIX}"):
        path.unlink()


def _sync_directory(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
