# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts Granian with the web application."""

import logging
import signal

from granian.constants import Interfaces, Loops
from granian.log import LogLevels
from granian.server import Server

from gossnab.service.logs import TRACE, level_number, logging_config
lazy from gossnab.config.settings import Settings


def serve(settings: Settings) -> None:
    level = level_number(settings.log)
    server = Server(
        "gossnab.web.app:create_app",
        factory=True,
        address=settings.server.host,
        port=settings.server.port,
        interface=Interfaces.ASGI,
        workers=1,
        runtime_threads=1,
        loop=Loops.asyncio,
        websockets=False,
        workers_kill_timeout=10,
        log_level=LogLevels(logging.getLevelName(max(level, logging.INFO)).lower()),
        log_access=level <= TRACE,
        # No path or address: a client may put anything there.
        log_access_format="%(method)s: status %(status)d in %(dt_ms).1f ms",
        # Granian applies this in the supervisor and in the worker.
        log_dictconfig=logging_config(settings.log),
    )
    # The hook runs after Granian has set its own handlers and before it starts the worker, which
    # inherits this. Granian would start a new worker that reads the file again.
    _ = server.on_startup(lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
    server.serve()
