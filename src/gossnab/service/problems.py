# SPDX-License-Identifier: AGPL-3.0-or-later
"""Names what is wrong at the moment, with the stable codes of 10.1."""

from datetime import timedelta

lazy from gossnab.service.lifecycle import Service

STALE_AFTER = timedelta(hours=6)


def current_problems(service: Service) -> list[str]:
    now = service.clock.now()
    official = (service.general, service.client)
    found = {
        "official_stale": any(
            now - (poller.last_success or service.started_at) > STALE_AFTER for poller in official
        ),
        "section_held": bool(service.general.snapshot and service.general.snapshot.holds),
        "storage_failed": any(poller.storage_failed for poller in official),
        "task_failing": any(task.failing for task in service.tasks),
    }
    return [code for code, applies in found.items() if applies]
