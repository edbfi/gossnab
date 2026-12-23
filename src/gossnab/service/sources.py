# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pollers of all sources, and what they hand to a build."""

from functools import partial
lazy from collections.abc import Callable
lazy from datetime import datetime
lazy from pathlib import Path

from msgspec import Struct

from gossnab.assembly.build import Confirmation, Inputs
from gossnab.catalog.general import section_ids
from gossnab.service.polling import Poller
from gossnab.sources import table
from gossnab.sources.codex_version import read_codex_version
from gossnab.sources.models_dev import read_metadata
from gossnab.sources.official import GeneralReader, read_client
from gossnab.sources.ultra_page import VALIDITY, read_ultra_page
from gossnab.storage import snapshots
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.codex.evidence import Evidence
lazy from gossnab.config.settings import Settings
lazy from gossnab.net.fetch import Session
lazy from gossnab.service.clock import Clock
lazy from gossnab.sources.codex_version import CodexVersion
lazy from gossnab.sources.models_dev import MetadataSnapshot
lazy from gossnab.sources.table import Source
lazy from gossnab.sources.ultra_page import UltraSnapshot

# The Ultra page can only be judged once there is an official catalog.
WAIT_FOR_OFFICIAL = 2.0


class Table(Struct, frozen=True, kw_only=True):
    """Where to fetch from; tests use a fake upstream."""

    general: Source = table.GENERAL
    client: Source = table.CLIENT
    metadata: Source = table.METADATA
    ultra: Source = table.ULTRA_PAGE
    codex_version: Source = table.CODEX_VERSION


class Sources:
    """`directory` is None if nothing is to be stored."""

    def __init__(
        self,
        directory: Path | None,
        *,
        table: Table,
        changed: Callable[[], None],
        clock: Clock,
    ) -> None:
        def saving[S](save: Callable[[Path, S], None]) -> Callable[[S], None]:
            return (lambda _: None) if directory is None else partial(save, directory)

        self._directory: Path | None = directory
        self._clock: Clock = clock
        self._changed: Callable[[], None] = changed
        self._started_at: datetime = clock.now()
        self.general: Poller[GeneralSnapshot] = Poller(
            table.general,
            reader=GeneralReader,
            mirror_reader=GeneralReader(mirror=True),
            save=saving(snapshots.save_general),
            changed=changed,
            clock=clock,
        )
        self.client: Poller[ClientSnapshot] = Poller(
            table.client,
            reader=lambda: read_client,
            save=saving(snapshots.save_client),
            changed=changed,
            clock=clock,
        )
        self.metadata: Poller[MetadataSnapshot] = Poller(
            table.metadata,
            reader=lambda: read_metadata,
            save=saving(snapshots.save_metadata),
            changed=changed,
            clock=clock,
        )
        self.ultra: Poller[UltraSnapshot] = Poller(
            table.ultra,
            reader=lambda: self._read_ultra,
            save=saving(snapshots.save_ultra),
            changed=changed,
            clock=clock,
        )

        # Only polled for the Codex module. Stored, because an older version may hide models, and
        # a pass without them would remove their evidence.
        self.codex_version: Poller[CodexVersion] = Poller(
            table.codex_version,
            reader=lambda: lambda _previous, body, _etag, _now: read_codex_version(body),
            save=saving(snapshots.save_codex_version),
            changed=lambda: None,
            clock=clock,
        )

    def restore(self) -> None:
        """Load what an earlier run stored."""
        if self._directory is not None:
            self.general.restore(snapshots.load_general(self._directory))
            self.client.restore(snapshots.load_client(self._directory))
            self.metadata.restore(snapshots.load_metadata(self._directory))
            self.ultra.restore(snapshots.load_ultra(self._directory))
            self.codex_version.restore(snapshots.load_codex_version(self._directory))

    async def check_ultra(self, session: Session) -> float:
        if self.general.snapshot is None:
            return WAIT_FOR_OFFICIAL
        until = self._confirmed_until()
        checked = self.ultra.last_success
        wait = await self.ultra.check(session)
        if self.ultra.last_success != checked and self._clock.now() >= until:
            # The list had expired, perhaps during this check, and the same IDs confirm again.
            self._changed()
        return wait

    def inputs(self, settings: Settings, evidence: Evidence | None) -> Inputs:
        """Return what to build from."""
        confirmation = None
        if self.ultra.snapshot is not None:
            confirmation = Confirmation(ids=self.ultra.snapshot.ids, until=self._confirmed_until())
        return Inputs(
            now=self._clock.now(),
            general=self.general.snapshot,
            client=self.client.snapshot,
            metadata=self.metadata.snapshot,
            confirmation=confirmation,
            evidence=evidence,
            sections=settings.sections,
            models=settings.models,
        )

    def _confirmed_until(self) -> datetime:
        # The time of the last check is not stored, so a restart begins it again.
        return (self.ultra.last_success or self._started_at) + VALIDITY

    def _read_ultra(
        self, _previous: UltraSnapshot | None, body: bytes, _etag: str | None, _now: datetime
    ) -> UltraSnapshot:
        general = self.general.snapshot
        section = None if general is None else general.sections.get("google-ultra")
        return read_ultra_page(body, section_ids(section))
