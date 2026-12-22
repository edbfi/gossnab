# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers `/status` (10.2)."""

from importlib.metadata import version

from litestar import HttpMethod, route
lazy from litestar.handlers import HTTPRouteHandler

from gossnab.service.problems import current_problems
lazy from gossnab.catalog.client import ClientSnapshot
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.service.lifecycle import Service
lazy from gossnab.service.polling import Poller
lazy from gossnab.service.publication import Document

VERSION = version("gossnab")


def status_handler(service: Service) -> HTTPRouteHandler:
    @route("/status", http_method=[HttpMethod.GET, HttpMethod.HEAD], sync_to_thread=False)
    def status() -> dict[str, object]:
        publication = service.builder.publication
        snapshot = service.general.snapshot
        return {
            "version": VERSION,
            "started_at": service.started_at,
            "problems": current_problems(service),
            "revisions": {
                "general": _revision(publication.general),
                "client": _revision(publication.client),
            },
            "sources": {
                poller.source.name: _source(poller) for poller in (service.general, service.client)
            },
            "held_sections": snapshot
            and {
                name: {"reason": hold.reason, "since": hold.since}
                for name, hold in snapshot.holds.items()
            },
        }

    return status


def _revision(document: Document | None) -> dict[str, object] | None:
    return document and {"etag": document.etag, "changed_at": document.changed_at}


def _source(poller: Poller[GeneralSnapshot] | Poller[ClientSnapshot]) -> dict[str, object]:
    checked = "ok" if poller.last_success else "pending"
    return {
        "state": "failing" if poller.error else checked,
        "last_check": poller.last_check,
        "last_success": poller.last_success,
        "next_check": poller.next_check,
        "error": poller.error,
    }
