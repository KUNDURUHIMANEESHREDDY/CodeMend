"""Seeded lint defects: F401 (unused import) and B006 (mutable default)."""

from __future__ import annotations

import hashlib

# The line above is the F401 seed: `hashlib` is imported and never used.


def accumulate(value: int, seen: list[int] = []) -> list[int]:
    """Extend an intentionally mutable default argument (the B006 seed)."""
    seen.append(value)
    return seen


def digest(payload: str) -> str:
    """An ordinary, well-behaved helper so the module is importable."""
    return "digest:" + payload
