# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asks connected Codex accounts, through CPA, which models they have."""

import asyncio
from contextlib import suppress
lazy from collections.abc import Awaitable, Callable, Mapping

import msgspec
from msgspec import Struct

from gossnab.codex.accounts import read_listing
from gossnab.codex.evidence import Outcome, read_answer
from gossnab.net.fetch import FetchError
from gossnab.sources.table import MIB
lazy from gossnab.codex.accounts import Account, Listing
lazy from gossnab.codex.templates import Template
lazy from gossnab.cpa.client import Calls

# Never derived from anything: CPA sends a real token to whatever address it is given.
MODELS_URL = "https://chatgpt.com/backend-api/codex/models?client_version="
CALL_SECONDS = 20.0
PASS_SECONDS = 120.0
LISTING_BYTES = 4 * MIB
ANSWER_BYTES = 16 * MIB


class Pass(Struct, frozen=True, kw_only=True):
    """What one pass learned. It holds identifiers and is not kept."""

    listing: Listing
    # One for each account in the listing.
    outcomes: tuple[Outcome, ...]
    # Why accounts are incomplete, one reason for each. They name no account.
    failures: tuple[str, ...]


async def ask_accounts(calls: Calls, version: str, asking: Callable[[], Awaitable[None]]) -> Pass:
    """Ask every account that is not paused once; raise FetchError or ValueError if CPA does not list them.

    `asking` is awaited before the first request to an account, if there is any.
    """
    end = asyncio.get_running_loop().time() + PASS_SECONDS
    # Alone, so that a wrong key costs one failed login.
    answer = await calls.send("GET", "credentials", deadline=CALL_SECONDS, max_bytes=LISTING_BYTES)
    if answer.status != 200:
        raise FetchError(f"unexpected HTTP status {answer.status}")
    listing = await asyncio.to_thread(read_listing, answer.body)
    # An account without an answer in time is incomplete.
    outcomes = [
        Outcome(plan=account.plan, answer=None, paused=account.paused)
        for account in listing.accounts
    ]
    failures = dict.fromkeys(range(len(outcomes)), "no answer in time")

    if any(not account.paused for account in listing.accounts):
        await asking()

    async def ask(index: int, account: Account) -> None:
        try:
            answer = await _ask(calls, account, version)
        except (FetchError, ValueError) as error:
            failures[index] = str(error)
        else:
            outcomes[index] = Outcome(plan=account.plan, answer=answer)
            del failures[index]

    with suppress(TimeoutError):
        async with asyncio.timeout_at(end), asyncio.TaskGroup() as tasks:
            for index, account in enumerate(listing.accounts):
                if account.paused:
                    # Left alone, as another request could prolong the pause.
                    failures[index] = "paused by CPA"
                else:
                    _ = tasks.create_task(ask(index, account))
    return Pass(listing=listing, outcomes=tuple(outcomes), failures=tuple(failures.values()))


async def _ask(calls: Calls, account: Account, version: str) -> Mapping[str, tuple[Template, ...]]:
    """Return the account's answer; raise FetchError or ValueError if there is no valid one."""
    request = {
        "auth_index": account.auth_index.reveal(),
        "method": "GET",
        "url": MODELS_URL + version,
        "header": {
            "Accept": "application/json",
            "Authorization": "Bearer $TOKEN$",  # CPA fills this in
            "Chatgpt-Account-Id": account.account_id.reveal(),
        },
    }
    answer = await calls.send(
        "POST",
        "requests/api-call",
        json=msgspec.json.encode(request),
        deadline=CALL_SECONDS,
        max_bytes=ANSWER_BYTES,
    )
    if answer.status != 200:
        raise FetchError(f"CPA answered with status {answer.status}")
    return await asyncio.to_thread(read_answer, answer.body)
