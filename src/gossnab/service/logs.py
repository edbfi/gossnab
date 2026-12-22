# SPDX-License-Identifier: AGPL-3.0-or-later
"""Describes how every process of the service logs."""

import json
import logging
from typing import override

lazy from gossnab.config.settings import Log


class JsonFormatter(logging.Formatter):
    """One JSON object per line."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["traceback"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def logging_config(log: Log) -> dict[str, object]:
    """Return the table for `logging.config.dictConfig`."""
    formatters = {
        "text": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
        "json": {"()": JsonFormatter},
    }
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": formatters,
        "handlers": {"console": {"class": "logging.StreamHandler", "formatter": log.format}},
        "root": {"handlers": ["console"], "level": log.level.upper()},
        "loggers": {},  # replaces Granian's own, whose handlers are not defined here
    }
