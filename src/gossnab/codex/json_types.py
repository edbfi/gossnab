# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tells the types of decoded JSON values apart."""

from typing import TypeIs


def is_object(value: object) -> TypeIs[dict[str, object]]:
    return isinstance(value, dict)  # JSON keys are always strings


def is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def json_type(value: object) -> type:
    """Return one type for each JSON type, which has only one for numbers."""
    return float if type(value) is int else type(value)
