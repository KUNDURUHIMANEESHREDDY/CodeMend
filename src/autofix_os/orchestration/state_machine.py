"""Repair task state machine."""

from __future__ import annotations

VALID_TRANSITIONS = {
    "queued": {"preparing", "cancelled"},
    "preparing": {"diagnosing", "failed", "cancelled", "timed_out"},
    "diagnosing": {"planned", "needs_human_review", "failed", "cancelled", "timed_out", "unresolved"},
    "planned": {"patching", "cancelled"},
    "patching": {"verifying", "failed", "cancelled", "timed_out"},
    "verifying": {"rescanning", "revision_pending", "rejected", "failed", "cancelled", "timed_out", "unresolved"},
    "rescanning": {"verified", "revision_pending", "rejected", "failed", "cancelled", "timed_out", "unresolved"},
    "revision_pending": {"patching", "cancelled", "unresolved"},
    "verified": set(),
    "rejected": set(),
    "unresolved": {"queued"},
    "cancelled": set(),
    "failed": set(),
    "timed_out": set(),
    "needs_human_review": {"diagnosing", "cancelled"},
    "stale": {"preparing"},
}


def can_transition(current: str, target: str) -> bool:
    return target in VALID_TRANSITIONS.get(current, set())


def transition(current: str, target: str) -> str:
    if not can_transition(current, target):
        raise ValueError(f"invalid repair task transition: {current} -> {target}")
    return target