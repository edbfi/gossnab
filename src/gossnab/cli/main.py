# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chooses the command to run."""

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(prog="gossnab")
    commands = parser.add_subparsers(required=True, metavar="command")
    _ = commands.add_parser("serve", help="run the service")
    _ = parser.parse_args()

    from gossnab.cli.serve import serve

    serve()
