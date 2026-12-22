# SPDX-License-Identifier: AGPL-3.0-or-later
"""Derives the general entry of a Codex model from its client template (8.5)."""

import msgspec
from msgspec import Raw

from gossnab.catalog import client
from gossnab.catalog.sections import SECTIONS
from gossnab.catalog.strict_json import trim
from gossnab.codex.json_types import is_list
lazy from gossnab.codex.templates import Template

# Efforts that CPA expects under `modes`.
MODES = frozenset({"ultra", "persistent"})
INPUT_MODALITIES = ("text", "image", "audio")


class Source(client.Template, frozen=True, kw_only=True):
    """What the entry is made from: the required fields and two whose type can vary."""

    input_modalities: object = None
    supports_search_tool: object = None


def build_entry(section: str, template: Template, max_output_tokens: int | None) -> Raw:
    """Return the entry for a filtered and complete template."""
    source = msgspec.convert(template, Source)
    efforts = [trim(level.effort) for level in source.supported_reasoning_levels]
    levels = [effort for effort in efforts if effort not in MODES]
    modes = [effort for effort in efforts if effort in MODES]
    given = source.input_modalities
    inputs = [name for name in INPUT_MODALITIES if is_list(given) and name in given]
    search = source.supports_search_tool
    entry = {
        "id": source.slug,
        "object": "model",
        "owned_by": SECTIONS[section].owned_by,
        "type": SECTIONS[section].type,
        "display_name": source.display_name,
        "description": source.description,
        "context_length": int(source.context_window),
        "max_completion_tokens": max_output_tokens,
        "supportedInputModalities": inputs or None,
        "supportedOutputModalities": ["text"],
        "thinking": {name: some for name, some in (("levels", levels), ("modes", modes)) if some},
        "native_capabilities": {"web_search": search} if isinstance(search, bool) else None,
    }
    # Absent rather than null (BLD-1).
    present = {name: value for name, value in entry.items() if value is not None}
    return Raw(msgspec.json.encode(present))
