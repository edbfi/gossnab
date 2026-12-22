# SPDX-License-Identifier: AGPL-3.0-or-later
"""Serves the two catalogs (WEB-1, WEB-2)."""

lazy from collections.abc import Callable

from litestar import HttpMethod, route
from litestar.response import Response
lazy from litestar.handlers import HTTPRouteHandler

lazy from gossnab.service.lifecycle import Service
lazy from gossnab.service.publication import Document


def catalog_handlers(service: Service) -> list[HTTPRouteHandler]:
    return [
        _handler("/models.json", lambda: service.builder.publication.general),
        _handler("/codex_client_models.json", lambda: service.builder.publication.client),
    ]


def _handler(path: str, current: Callable[[], Document | None]) -> HTTPRouteHandler:
    @route(path, http_method=[HttpMethod.GET, HttpMethod.HEAD], sync_to_thread=False)
    def catalog() -> Response[bytes]:
        document = current()
        if document is None:
            # CPA keeps what it has. An incomplete catalog would make it drop models (5.2).
            return Response(
                b'{"detail":"no catalog yet"}', status_code=503, media_type="application/json"
            )
        return Response(
            document.body,
            media_type="application/json",
            headers={"ETag": document.etag, "Cache-Control": "no-cache"},
        )

    return catalog
