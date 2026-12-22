# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chooses the command to run."""

import argparse
import os
import sys
from pathlib import Path
from typing import cast

from gossnab.config.load import CONFIG_VARIABLE, SettingsError, load_settings
from gossnab.storage.lock import DirectoryError, lock_directory

# Only the server needs Granian (15.2).
lazy from gossnab.cli.check import check
lazy from gossnab.cli.serve import serve

COMMANDS = {
    "serve": "run the service",
    "check": "fetch the public sources once and show what would be added",
}


def main() -> None:
    parser = argparse.ArgumentParser(prog="gossnab")
    commands = parser.add_subparsers(required=True, metavar="command", dest="command")
    for name, purpose in COMMANDS.items():
        command = commands.add_parser(name, help=purpose)
        _ = command.add_argument(
            "--config", metavar="FILE", help=f"TOML file; overrides {CONFIG_VARIABLE}"
        )
    arguments = cast("dict[str, str | None]", vars(parser.parse_args()))
    config = arguments["config"]

    # The worker is a new process and loads the same file again (ARC-7).
    if config == "":
        raise SystemExit("gossnab: --config: must not be empty")
    if config is not None:
        os.environ[CONFIG_VARIABLE] = config
    if path := os.environ.get(CONFIG_VARIABLE):
        os.environ[CONFIG_VARIABLE] = str(Path(path).resolve())
    try:
        settings = load_settings(os.environ)
        if arguments["command"] == "check":
            sys.exit(0 if check(settings) else 1)
        # The worker takes the lock for good. Trying it here gives a clear message.
        with lock_directory(settings.storage.directory):
            pass
    except (SettingsError, DirectoryError) as error:
        raise SystemExit(f"gossnab: {error}") from None
    serve(settings)
