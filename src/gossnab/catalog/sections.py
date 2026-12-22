# SPDX-License-Identifier: AGPL-3.0-or-later
"""The section table: how Gossnab treats each section it can add models to (7.1)."""

# Sections that get additions from public metadata.
AUTOMATIC = frozenset({"claude", "gemini", "aistudio", "vertex", "copilot", "google-ultra"})
# Sections that get additions only from what connected Codex accounts report.
CODEX = frozenset({"codex-free", "codex-team", "codex-plus", "codex-pro"})
