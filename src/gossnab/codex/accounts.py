# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decides which connected accounts are asked for their models."""

lazy from collections.abc import Iterator

import msgspec
from msgspec import Struct

from gossnab.catalog.strict_json import trim
from gossnab.codex.json_types import is_list, is_object
from gossnab.codex.plans import normalize_plan
from gossnab.codex.templates import Identifiers
from gossnab.config.settings import Secret
lazy from gossnab.config.settings import Settings


class Account(Struct, frozen=True, kw_only=True):
    """What a request needs. `Secret` can be neither shown nor stored."""

    auth_index: Secret
    account_id: Secret
    plan: str
    # CPA says that it cannot be used for now, for example because of a rate limit.
    paused: bool


class Listing(Struct, frozen=True, kw_only=True):
    accounts: tuple[Account, ...]
    # How many were left out because their plan is missing.
    plan_unknown: int
    # Those of all credentials, also of other providers and disabled ones.
    identifiers: Identifiers


def is_active(settings: Settings) -> bool:
    """Return whether accounts are asked and evidence counts."""
    return settings.cpa is not None and settings.codex.enabled


def read_listing(data: bytes) -> Listing:
    """Read CPA's list of credentials, or raise ValueError without quoting any of it."""
    try:
        files = msgspec.json.decode(data, type=dict[str, object]).get("files")
    except ValueError, RecursionError:
        files = None
    if not is_list(files):
        raise ValueError("the answer is not a list of credentials")

    accounts: list[Account] = []
    identifiers: list[str] = []
    plan_unknown = 0
    for file in files:
        if not is_object(file):
            # Perhaps a file name. In a list, words such as "active" would count as well.
            identifiers += [file] if isinstance(file, str) else []
            continue
        given = file.get("id_token")
        token = given if is_object(given) else {}
        account_id = token.get("chatgpt_account_id")
        for value in (account_id, *map(file.get, ("id", "name", "auth_index", "email"))):
            identifiers += _texts(value)
        if not _can_be_asked(file):
            continue
        plan = normalize_plan(_text(token.get("plan_type")))
        index, account = _text(file.get("auth_index")), _text(account_id)
        if not plan:
            plan_unknown += 1
        elif index and account:
            accounts.append(
                Account(
                    auth_index=Secret(index),
                    account_id=Secret(account),
                    plan=plan,
                    # Not `quota_blocked`, which CPA always sets if one of several models is limited.
                    paused=bool(file.get("unavailable")),
                )
            )
    return Listing(
        accounts=tuple(accounts), plan_unknown=plan_unknown, identifiers=Identifiers(identifiers)
    )


def _can_be_asked(file: dict[str, object]) -> bool:
    # A flag of a wrong type counts as set, which leaves the account alone.
    return (
        _text(file.get("provider")).lower() == "codex"
        and _text(file.get("status")).lower() != "disabled"
        and _text(file.get("account_type")).lower() != "api_key"
        and not any(map(file.get, ("disabled", "requires_sign_in", "use_siwc")))
    )


def _text(value: object) -> str:
    return trim(value) if isinstance(value, str) else ""


def _texts(value: object) -> Iterator[str]:
    """Yield the text in a value, whatever its type should have been."""
    pending = [value]
    while pending:
        item = pending.pop()
        if is_list(item):
            pending += item
        elif is_object(item):
            pending += item.values()
        elif isinstance(item, (str, int)):
            yield str(item)
