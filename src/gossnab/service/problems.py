# SPDX-License-Identifier: AGPL-3.0-or-later
"""Names what is wrong at the moment, with the stable codes of 10.1."""

from datetime import timedelta

from gossnab.assembly.report import added
lazy from gossnab.service.lifecycle import Service

STALE_AFTER = timedelta(hours=6)


def current_problems(service: Service) -> list[str]:
    now = service.clock.now()
    sources = service.sources
    pollers = {
        "official_stale": (sources.general, sources.client),
        "metadata_stale": (sources.metadata,),
        "ultra_page_stale": (sources.ultra,),
    }
    problems = [
        code
        for code, group in pollers.items()
        if any(now - (p.last_success or service.started_at) > STALE_AFTER for p in group)
    ]
    metadata = sources.metadata.snapshot
    if metadata is not None and "metadata_stale" not in problems:
        # One provider can stay broken while the others arrive.
        held = metadata.holds.values()
        problems += ["metadata_stale"] * any(now - hold.since > STALE_AFTER for hold in held)
    snapshot = sources.general.snapshot
    everything = [poller for group in pollers.values() for poller in group]
    others = {
        "section_held": snapshot is not None and bool(snapshot.holds),
        "history_full": snapshot is not None and None in snapshot.removed.values(),
        "claude_id_pattern": _unfamiliar_claude_id(service),
        "storage_failed": any(poller.saver.failed for poller in everything)
        or (service.codex is not None and service.codex.saver.failed),
        "build_failed": service.builder.failed,
        "task_failing": any(task.failing for task in service.tasks),
    }
    problems += [code for code, applies in others.items() if applies]
    return problems + _management_problems(service) + _codex_problems(service)


def _unfamiliar_claude_id(service: Service) -> bool:
    report = service.builder.report
    if report is None or report.selection is None:
        return False
    rejected = report.selection.rejections.get("claude", ())
    names = {r.id for r in rejected if r.reason == "id_pattern"}
    # A verified manual entry can cover the new name.
    if names:
        names.difference_update(row.id for row in added(report) if row.section == "claude")
    return bool(names)


def _management_problems(service: Service) -> list[str]:
    trouble = service.management and service.management.trouble
    result = service.notifier and service.notifier.result
    codes = [trouble and trouble.code, result and result.problem]
    return list(dict.fromkeys(code for code in codes if code))


def _codex_problems(service: Service) -> list[str]:
    if service.codex is None:
        return []
    report = service.builder.report
    found = {
        "codex_incomplete": service.codex.incomplete or service.codex.error is not None,
        "codex_plan_unknown": service.codex.plan_unknown,
        "codex_withheld": report is not None and bool(report.codex.withheld),
    }
    return [code for code, applies in found.items() if applies]
