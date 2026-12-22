# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers `/health`."""

from litestar import HttpMethod, route
from litestar.response import Response

# Until the official catalogs are fetched (M1), the service never gets past this state.
STARTING = b'{"status":"starting","general":false,"client":false,"problems":[]}'


@route("/health", http_method=[HttpMethod.GET, HttpMethod.HEAD], sync_to_thread=False)
def health() -> Response[bytes]:
    return Response(STARTING, status_code=503, media_type="application/json")
