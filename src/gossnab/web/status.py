# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers `/status` (10.2)."""

from importlib.metadata import version
from typing import Protocol
lazy from collections.abc import Mapping
lazy from datetime import datetime

from litestar import HttpMethod, route
lazy from litestar.handlers import HTTPRouteHandler

from gossnab.assembly.report import added, left_out
from gossnab.codex.evidence import live_tiers
from gossnab.service.problems import current_problems
lazy from gossnab.service.lifecycle import Service
lazy from gossnab.service.publication import Document
lazy from gossnab.sources.table import Source

VERSION = version("gossnab")


class Checked(Protocol):
    """What this report needs of a poller, whatever it polls."""

    source: Source
    last_check: datetime | None
    last_success: datetime | None
    next_check: datetime | None
    error: str | None


class Held(Protocol):
    @property
    def reason(self) -> str: ...
    @property
    def since(self) -> datetime: ...


def status_handler(service: Service) -> HTTPRouteHandler:
    @route("/status", http_method=[HttpMethod.GET, HttpMethod.HEAD], sync_to_thread=False)
    def status() -> dict[str, object]:
        publication = service.builder.publication
        report = service.builder.report
        sources = service.sources
        general, metadata = sources.general.snapshot, sources.metadata.snapshot
        pollers: list[Checked] = [sources.general, sources.client, sources.metadata, sources.ultra]
        if service.codex is not None and service.codex.asks_npm:
            pollers.append(sources.codex_version)
        automatic = service.settings.sections.automatic
        return {
            "version": VERSION,
            "started_at": service.started_at,
            "problems": current_problems(service),
            "revisions": {
                "general": _revision(publication.general),
                "client": _revision(publication.client),
            },
            "sources": {poller.source.name: _source(poller) for poller in pollers},
            "held_sections": _held({} if general is None else general.holds),
            "held_providers": _held({} if metadata is None else metadata.holds),
            "management": _management(service),
            "codex": _codex(service),
            "added": [] if report is None else added(report),
            "left_out": [] if report is None else left_out(report, automatic),
        }

    return status


def _revision(document: Document | None) -> dict[str, object] | None:
    return document and {"etag": document.etag, "changed_at": document.changed_at}


def _source(poller: Checked) -> dict[str, object]:
    checked = "ok" if poller.last_success else "pending"
    return {
        "state": "failing" if poller.error else checked,
        "last_check": poller.last_check,
        "last_success": poller.last_success,
        "next_check": poller.next_check,
        "error": poller.error,
    }


def _held(holds: Mapping[str, Held]) -> dict[str, object]:
    return {name: {"reason": hold.reason, "since": hold.since} for name, hold in holds.items()}


def _codex(service: Service) -> dict[str, object]:
    module = service.codex
    if module is None:
        return {"state": "inactive"}
    checked = "pending" if module.last_pass is None else "ok"
    tiers = live_tiers(module.evidence, service.clock.now()).values()
    return {
        "state": "failing" if module.error else checked,
        "error": module.error,
        "client_version": module.version,
        "last_pass": module.last_pass,
        "next_pass": module.next_pass,
        # Not for each tier, as that would tell which plans the accounts have.
        "evidence_until": min((tier.until for tier in tiers), default=None),
    }


def _management(service: Service) -> dict[str, object]:
    if service.management is None or service.notifier is None:
        return {"state": "not configured"}
    trouble, reload = service.management.trouble, service.notifier.result
    if trouble is not None:
        state, error = "stopped", trouble.reason
    elif reload is None:
        state, error = "pending", None
    else:
        state, error = "failing" if reload.problem else "ok", reload.error
    return {
        "state": state,
        "error": error,
        "last_reload": service.notifier.last_success,
        "catalogs": {} if reload is None else reload.sources,
    }
