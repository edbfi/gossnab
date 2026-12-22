# SPDX-License-Identifier: AGPL-3.0-or-later
"""The source table: where each document comes from and within which bounds (6.1)."""

from msgspec import Struct

MIB = 1024 * 1024
OFFICIAL = "https://raw.githubusercontent.com/router-for-me/models/refs/heads/main"
MIRROR = "https://models.router-for.me"


class Source(Struct, frozen=True, kw_only=True):
    """Intervals and deadlines are in seconds, sizes in bytes."""

    name: str
    url: str
    mirror: str | None = None
    interval: float
    deadline: float
    max_bytes: int


def _official(name: str, file: str) -> Source:
    return Source(
        name=name,
        url=f"{OFFICIAL}/{file}",
        mirror=f"{MIRROR}/{file}",
        interval=300,
        deadline=25,
        max_bytes=8 * MIB,
    )


GENERAL = _official("official-general", "models.json")
CLIENT = _official("official-client", "codex_client_models.json")
METADATA = Source(
    name="models-dev",
    url="https://models.dev/api.json",
    interval=300,
    deadline=45,
    max_bytes=32 * MIB,
)
ULTRA_PAGE = Source(
    name="ultra-page",
    url="https://aistudio.google.com/docs/google-ai-plan-in-other-apps.md",
    interval=3600,
    deadline=25,
    max_bytes=MIB,
)
CODEX_VERSION = Source(
    name="codex-version",
    url="https://registry.npmjs.org/@openai%2fcodex/latest",
    interval=3600,
    deadline=15,
    max_bytes=MIB,
)
