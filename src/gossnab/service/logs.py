# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides how the service logs and keeps the log files."""

import json
import logging
from contextlib import contextmanager, suppress
from logging.handlers import RotatingFileHandler, WatchedFileHandler
from pathlib import Path
from typing import override
lazy from collections.abc import Generator

lazy from gossnab.config.settings import Log

FILE = Path("logs", "gossnab.log")
# Below DEBUG: every wait and every decision about a model.
TRACE = 5
logging.addLevelName(TRACE, "TRACE")

logger = logging.getLogger(__name__)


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
    level = level_number(log)
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"chosen": {"()": _formatter, "format": log.format}},
        "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "chosen"}},
        # Libraries log less, as their details are not ours to vouch for.
        "root": {"handlers": ["console"], "level": max(level, logging.INFO)},
        # Replaces Granian's own, whose handlers are not defined here.
        "loggers": {"gossnab": {"level": level}},
    }


def level_number(log: Log) -> int:
    return TRACE if log.level == "trace" else logging.getLevelNamesMapping()[log.level.upper()]


@contextmanager
def log_file(log: Log, directory: Path) -> Generator[None]:
    """Also log to a file. Only for the process that holds the directory's lock, because two
    processes must not rotate the same file.
    """
    if not log.file:
        yield
        return
    path = directory / FILE
    try:
        path.parent.mkdir(mode=0o700, exist_ok=True)
        handler = (
            RotatingFileHandler(
                path,
                maxBytes=log.max_megabytes * 1_000_000,
                backupCount=log.files - 1,
                encoding="utf-8",
            )
            if log.rotate
            else WatchedFileHandler(path, encoding="utf-8")
        )
    except OSError as error:
        logger.warning("no log file: %s: %s", path, error.strerror)
        yield
        return
    handler.setFormatter(_formatter(log.format))
    root = logging.getLogger()
    root.addHandler(handler)
    # If the disk is full, Python would print what each record was made of, which may be private.
    raising, logging.raiseExceptions = logging.raiseExceptions, False
    try:
        yield
    except Exception:
        # Granian only tells standard error.
        logger.critical("stopping because of an error", exc_info=True)
        raise
    finally:
        logging.raiseExceptions = raising
        root.removeHandler(handler)
        with suppress(OSError):  # the last lines may not fit on the disk
            handler.close()


def _formatter(format: str) -> logging.Formatter:
    if format == "json":
        return JsonFormatter()
    return logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
