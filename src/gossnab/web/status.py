# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers `/status`."""

from importlib.metadata import version

from litestar import HttpMethod, route

VERSION = version("gossnab")


@route("/status", http_method=[HttpMethod.GET, HttpMethod.HEAD], sync_to_thread=False)
def status() -> dict[str, str]:
    return {"version": VERSION}
