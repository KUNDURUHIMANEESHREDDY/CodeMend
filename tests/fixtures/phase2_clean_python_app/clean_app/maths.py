"""A deliberately clean module: no lint, type, security or secret defects."""

from __future__ import annotations

from typing import Any

DEFAULT_TIMEOUT_SECONDS = 30


def add(first: int, second: int) -> int:
    """Return the sum of two integers."""
    return first + second


def describe(value: str) -> str:
    """Return a trimmed, upper-cased label."""
    return value.strip().upper()


def first_item(items: list[Any]) -> Any | None:
    """Return the first item, or None for an empty sequence."""
    if not items:
        return None
    return items[0]
