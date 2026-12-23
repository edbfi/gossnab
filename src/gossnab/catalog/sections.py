# SPDX-License-Identifier: AGPL-3.0-or-later
"""The section table: how Gossnab treats each section of the general catalog."""

import re

from msgspec import Struct

# The models.dev providers Gossnab reads.
PROVIDERS = ("anthropic", "google", "google-vertex", "github-copilot")

# What a Google model ID looks like, before the word exclusions of 7.2.
GOOGLE_ID = re.compile(r"gemini-[a-z0-9]+([.-][a-z0-9]+)*")
# Google models for other purposes than text generation, and moving names.
GOOGLE_EXCLUDED_WORDS = frozenset(
    {
        *("latest", "embedding", "tts", "live", "audio", "image", "banana", "omni", "robotics"),
        *("transcribe", "computer", "research", "decision", "customtools"),
    }
)
GOOGLE_INPUT = ("text", "image", "audio", "video")


class Automatic(Struct, frozen=True, kw_only=True):
    """Which records of which provider may be added."""

    provider: str
    # An ID must match as a whole and contain none of the words between its dashes.
    id_pattern: re.Pattern[str]
    excluded_words: frozenset[str] = frozenset()
    # Withdrawals known before local tracking began.
    previously_official: frozenset[str] = frozenset()
    # Google's Ultra page must list the ID, and an empty section stays empty.
    ultra: bool = False


class Section(Struct, frozen=True, kw_only=True):
    """A section that can get additions, and what its entries look like."""

    # None if only connected accounts can add models.
    automatic: Automatic | None = None
    owned_by: str
    type: str
    # What precedes the ID in the field `name`; None leaves the field out.
    name_prefix: str | None = None
    input_modalities: tuple[str, ...] = ("text", "image")
    # The sections that may have an official entry for the same model, best first.
    donors: tuple[str, ...] = ()
    donor_thinking: bool = True
    # Whether the level "none" is kept, and whether token budgets are used.
    level_none: bool = False
    budgets: bool = True
    # What `dynamic_allowed` says next to levels; None leaves it out.
    dynamic_allowed: bool | None = None


def _google(
    provider: str,
    *,
    donors: tuple[str, ...],
    type: str = "gemini",
    name_prefix: str = "models/",
    donor_thinking: bool = True,
    ultra: bool = False,
    previously_official: tuple[str, ...] = (),
) -> Section:
    return Section(
        automatic=Automatic(
            provider=provider,
            id_pattern=GOOGLE_ID,
            excluded_words=GOOGLE_EXCLUDED_WORDS,
            ultra=ultra,
            previously_official=frozenset(previously_official),
        ),
        owned_by="google",
        type=type,
        name_prefix=name_prefix,
        input_modalities=GOOGLE_INPUT,
        donors=donors,
        donor_thinking=donor_thinking,
        budgets=False,
    )


_CODEX = Section(owned_by="openai", type="openai")

# Every section that can get additions. All others pass through unchanged.
SECTIONS = {
    "claude": Section(
        automatic=Automatic(
            provider="anthropic",
            id_pattern=re.compile(r"claude-[a-z0-9]+(-[a-z0-9]+)*"),
        ),
        owned_by="anthropic",
        type="claude",
        dynamic_allowed=True,
    ),
    # router-for-me/models commit 8cb10f6 withdrew this ID from Gemini alone.
    "gemini": _google(
        "google", donors=("aistudio", "vertex"), previously_official=("gemini-4-carbon",)
    ),
    "aistudio": _google("google", donors=("gemini", "vertex")),
    "vertex": _google(
        "google-vertex", donors=("gemini", "aistudio"), name_prefix="", donor_thinking=False
    ),
    "google-ultra": _google(
        "google", donors=("gemini", "aistudio", "vertex"), type="google-ultra", ultra=True
    ),
    "copilot": Section(
        automatic=Automatic(
            provider="github-copilot",
            id_pattern=re.compile(r"[a-z0-9]+([.-][a-z0-9]+)*"),
        ),
        owned_by="copilot",
        type="copilot",
        level_none=True,
    ),
    "codex-free": _CODEX,
    "codex-team": _CODEX,
    "codex-plus": _CODEX,
    "codex-pro": _CODEX,
}

# Sections that get additions from public metadata.
AUTOMATIC = frozenset(name for name, section in SECTIONS.items() if section.automatic)
# Sections that get additions only from what connected Codex accounts report.
CODEX = frozenset(SECTIONS) - AUTOMATIC
# Sections CPA reads.
CONSUMED = AUTOMATIC | CODEX | {"kimi", "antigravity", "xai", "meta"}
# Sections CPA decodes, where one bad entry rejects the whole file. "devin" is a leftover.
DECODED = CONSUMED | {"devin"}
# Consumed sections that CPA handles safely when they are empty.
SAFE_WHEN_EMPTY = frozenset({"meta", "google-ultra"})
