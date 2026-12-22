# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts Granian with the web application."""

import os

from granian.constants import Interfaces, Loops
from granian.server import Server


def serve() -> None:
    Server(
        "gossnab.web.app:create_app",
        factory=True,
        address=os.environ.get("GOSSNAB_HOST", "127.0.0.1"),
        port=int(os.environ.get("GOSSNAB_PORT", "8318")),
        interface=Interfaces.ASGI,
        workers=1,
        runtime_threads=1,
        loop=Loops.asyncio,
        websockets=False,
        workers_kill_timeout=10,
    ).serve()
