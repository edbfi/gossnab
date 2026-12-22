# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reserves the storage directory for one process (STO-6, STO-8)."""

import fcntl
import os
from contextlib import contextmanager
from tempfile import TemporaryFile
lazy from collections.abc import Generator
lazy from pathlib import Path

from gossnab.storage.atomic import remove_leftovers


class DirectoryError(Exception):
    """The directory cannot be used. The message is meant for the user."""


@contextmanager
def lock_directory(directory: Path) -> Generator[None]:
    """Prepare the directory and hold its lock, or raise DirectoryError.

    The system releases the lock when the process ends, however it ends.
    """
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as error:
        raise _not_writable(directory, error) from error
    try:
        _prepare(directory, descriptor)
        yield
    finally:
        os.close(descriptor)


def _prepare(directory: Path, descriptor: int) -> None:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise DirectoryError(f"{directory} is in use by another Gossnab") from None
    except OSError as error:
        raise DirectoryError(f"{directory} cannot be locked: {error.strerror}") from error
    try:
        # Permission bits do not tell about read-only mounts, so try it.
        with TemporaryFile(dir=directory):
            pass
        remove_leftovers(directory)
    except OSError as error:
        raise _not_writable(directory, error) from error


def _not_writable(directory: Path, error: OSError) -> DirectoryError:
    return DirectoryError(f"{directory} is not writable: {error.strerror}")
