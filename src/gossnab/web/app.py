# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assembles the Litestar application."""

from litestar import HttpMethod, Litestar
from litestar.datastructures import MutableScopeHeaders
from litestar.exceptions import MethodNotAllowedException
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
        before_send=[_offer_source],
    )


def _reject_options(request: Request[object, object, State]) -> None:
    # Litestar answers OPTIONS by itself; WEB-4 allows only GET and HEAD.
    if request.method == HttpMethod.OPTIONS:
        raise MethodNotAllowedException


async def _offer_source(message: Message, _: Scope) -> None:
    # A hook rather than response headers, because error responses need it too (WEB-5).
    if message["type"] == "http.response.start":
        MutableScopeHeaders.from_message(message)["Link"] = f'<{SOURCE_URL}>; rel="source"'
