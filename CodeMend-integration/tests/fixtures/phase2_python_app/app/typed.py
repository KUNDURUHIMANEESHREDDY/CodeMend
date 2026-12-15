"""Seeded type error: the annotated return type does not match the returned value."""

from __future__ import annotations


def add(first: int, second: int) -> int:
    """Return a number -- except it deliberately returns a string instead."""
    return "not-an-integer"


def describe(value: str) -> str:
    """A clean, correctly-annotated function so only the seed is reported."""
    return value.strip()
