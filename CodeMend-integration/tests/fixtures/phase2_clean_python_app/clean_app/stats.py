"""A second clean module so the fixture has more than one analysable file."""

from __future__ import annotations


def summarise(values: list[int]) -> dict[str, int]:
    """Return count and total for a list of integers."""
    return {"count": len(values), "total": sum(values)}
