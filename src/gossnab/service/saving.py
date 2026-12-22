# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writes one file in the background, and again after a failure (STO-4, STO-6)."""

import asyncio
import logging
lazy from collections.abc import Callable

logger = logging.getLogger(__name__)


class Saver[S]:
    def __init__(self, name: str, save: Callable[[S], None]) -> None:
        self.failed: bool = False
        self._name: str = name
        self._save: Callable[[S], None] = save
        self._saved: S | None = None

    def loaded(self, value: S | None) -> None:
        """Remember what the file already holds."""
        self._saved = value

    async def store(self, value: S | None) -> None:
        """Save a value that differs from the file; a failure is reported, not raised."""
        if value is None or value == self._saved:
            return
        saving = asyncio.create_task(asyncio.to_thread(self._save, value))
        try:
            # The thread goes on after a cancellation, and the directory must stay locked until
            # it is done (STO-8).
            _ = await asyncio.wait([saving])
        except asyncio.CancelledError:
            _ = await asyncio.wait([saving])
            raise
        finally:
            # After a failed write the file may hold either revision.
            self._saved = value if self._succeeded(saving) else None

    def _succeeded(self, saving: asyncio.Task[None]) -> bool:
        try:
            saving.result()
        except OSError as error:
            self.failed = True
            logger.warning("%s: cannot save: %s", self._name, error.strerror)
        else:
            self.failed = False
        return not self.failed
