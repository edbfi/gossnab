# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fetches the public sources once and prints what would be added (11.1)."""

import asyncio
from itertools import groupby

from gossnab.assembly.report import Added, LeftOut, added, left_out
from gossnab.service.lifecycle import Service
lazy from gossnab.config.settings import Settings
lazy from gossnab.service.sources import Table


def check(settings: Settings, table: Table | None = None) -> bool:
    """Print the result; return whether both catalogs could be built."""
    service = Service(settings, table=table, store=False)
    asyncio.run(service.check_once())
    sources = service.sources
    for poller in (sources.general, sources.client, sources.metadata, sources.ultra):
        if poller.error is not None:
            _print(f"{poller.source.name}: {poller.error}")
    report = service.builder.report
    if report is not None:
        lines = [*added(report), *left_out(report, settings.sections.automatic)]
        lines.sort(key=lambda line: (line.section, isinstance(line, LeftOut), line.id))
        for section, group in groupby(lines, key=lambda line: line.section):
            print(section)
            for line in group:
                _print(f"  {_describe(line)}")
    publication = service.builder.publication
    complete = publication.general is not None and publication.client is not None
    return complete and not service.builder.failed


def _print(line: str) -> None:
    """Print one line, whatever upstream has put into an ID."""
    print("".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in line))


def _describe(line: Added | LeftOut) -> str:
    released = f"released {line.released}" if line.released else None
    if isinstance(line, LeftOut):
        details = [line.reason, released, "manual" if line.origin == "manual" else None]
        sign = "-"
    else:
        donor = f"donor {line.donor}" if line.donor else None
        details = [line.origin, released, donor, *line.notes]
        sign = "+"
    return f"{sign} {line.id}: {', '.join(detail for detail in details if detail)}"
