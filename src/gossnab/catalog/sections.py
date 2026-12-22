# SPDX-License-Identifier: AGPL-3.0-or-later
"""The section table: how Gossnab treats each section of the general catalog (3.2, 7.1)."""

import re

# Sections that get additions from public metadata.
AUTOMATIC = frozenset({"claude", "gemini", "aistudio", "vertex", "copilot", "google-ultra"})
# Sections that get additions only from what connected Codex accounts report.
CODEX = frozenset({"codex-free", "codex-team", "codex-plus", "codex-pro"})
# Sections CPA reads.
CONSUMED = AUTOMATIC | CODEX | {"kimi", "antigravity", "xai", "meta"}
# Sections CPA decodes, where one bad entry rejects the whole file. "devin" is a leftover.
DECODED = CONSUMED | {"devin"}
# Consumed sections that CPA handles safely when they are empty (OFF-4).
SAFE_WHEN_EMPTY = frozenset({"meta", "google-ultra"})

# The models.dev providers Gossnab reads (MET-1).
PROVIDERS = ("anthropic", "google", "google-vertex", "github-copilot")

# What a Google model ID looks like, before the word exclusions of 7.2 (ULT-1).
GOOGLE_ID = re.compile(r"gemini-[a-z0-9]+([.-][a-z0-9]+)*")
