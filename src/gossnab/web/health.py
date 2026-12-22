# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers `/health` (10.1)."""

from litestar import HttpMethod, route
from litestar.response import Response
lazy from litestar.handlers import HTTPRouteHandler

from gossnab.service.problems import current_problems
lazy from gossnab.service.lifecycle import Service


def health_handler(service: Service) -> HTTPRouteHandler:
    @route("/health", http_method=[HttpMethod.GET, HttpMethod.HEAD], sync_to_thread=False)
    def health() -> Response[dict[str, object]]:
        publication = service.builder.publication
        problems = current_problems(service)
        ready = publication.general is not None
        state: dict[str, object] = {
            "status": ("degraded" if problems else "ok") if ready else "starting",
            "general": ready,
            "client": publication.client is not None,
            "problems": problems,
        }
        return Response(state, status_code=200 if ready else 503)

    return health
