# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assembles the Litestar application."""

from litestar import HttpMethod, Litestar
from litestar.datastructures import MutableScopeHeaders
from litestar.exceptions import MethodNotAllowedException
from litestar.status_codes import HTTP_405_METHOD_NOT_ALLOWED
lazy from litestar import Request
lazy from litestar.datastructures import State
lazy from litestar.types import Message, Scope

from gossnab.web.health import health
from gossnab.web.status import status

SOURCE_URL = "https://github.com/edbfi/gossnab"


def create_app() -> Litestar:
    return Litestar(
        [health, status],
        openapi_config=None,
        before_request=_reject_options,
        before_send=[_complete_headers],
    )


async def _reject_options(request: Request[object, object, State]) -> None:
    # Litestar answers OPTIONS by itself; WEB-4 allows only GET and HEAD.
    if request.method == HttpMethod.OPTIONS:
        raise MethodNotAllowedException


async def _complete_headers(message: Message, _: Scope) -> None:
    # A hook rather than response headers, because error responses need these too.
    if message["type"] == "http.response.start":
        headers = MutableScopeHeaders.from_message(message)
        headers["Link"] = f'<{SOURCE_URL}>; rel="source"'  # WEB-5
        if message["status"] == HTTP_405_METHOD_NOT_ALLOWED:
            headers["Allow"] = "GET, HEAD"  # Litestar would add OPTIONS (WEB-4)
