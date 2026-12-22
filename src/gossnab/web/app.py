# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assembles the Litestar application."""

import logging
import os

from litestar import HttpMethod, Litestar
from litestar.datastructures import MutableScopeHeaders
from litestar.exceptions import HTTPException, MethodNotAllowedException
from litestar.status_codes import HTTP_405_METHOD_NOT_ALLOWED
lazy from litestar import Request
lazy from litestar.datastructures import State
lazy from litestar.types import Message, Scope

from gossnab.config.load import load_settings
from gossnab.service.lifecycle import Service
from gossnab.web.catalogs import catalog_handlers
from gossnab.web.health import health_handler
from gossnab.web.status import status_handler

logger = logging.getLogger(__name__)


def create_app(service: Service | None = None) -> Litestar:
    """Build the application in the worker process, which loads the settings itself (ARC-7)."""
    settings = load_settings(os.environ)
    service = service or Service(settings.storage.directory)
    link = f'<{settings.server.source_url}>; rel="source"'

    async def complete_headers(message: Message, _: Scope) -> None:
        # A hook rather than response headers, because error responses need these too.
        if message["type"] == "http.response.start":
            headers = MutableScopeHeaders.from_message(message)
            headers["Link"] = link  # WEB-5
            if message["status"] == HTTP_405_METHOD_NOT_ALLOWED:
                headers["Allow"] = "GET, HEAD"  # Litestar would add OPTIONS (WEB-4)

    return Litestar(
        [*catalog_handlers(service), health_handler(service), status_handler(service)],
        lifespan=[lambda _: service.running()],
        openapi_config=None,
        logging_config=None,  # Granian has applied ours already
        after_exception=[_log_unexpected],
        before_request=_reject_options,
        before_send=[complete_headers],
    )


async def _reject_options(request: Request[object, object, State]) -> None:
    # Litestar answers OPTIONS by itself; WEB-4 allows only GET and HEAD.
    if request.method == HttpMethod.OPTIONS:
        raise MethodNotAllowedException


async def _log_unexpected(error: Exception, scope: Scope) -> None:
    if not isinstance(error, HTTPException):
        logger.error("request for %s failed", scope["path"], exc_info=error)
