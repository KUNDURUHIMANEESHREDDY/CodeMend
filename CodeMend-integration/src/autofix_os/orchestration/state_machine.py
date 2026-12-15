"""Repair task state machine."""

from __future__ import annotations

VALID_TRANSITIONS = {
    "queued": {"preparing", "cancelled"},
    "preparing": {"diagnosing", "failed", "cancelled", "timed_out"},
    "diagnosing": {"planned", "needs_human_review", "failed", "cancelled", "timed_out", "unresolved", "preparing"},
    "planned": {"patching", "cancelled", "failed", "preparing"},
    # "unresolved" and "rejected" are reachable from "patching": this is where the
    # diff-policy pre-check runs, on a patch that has been generated but not yet
    # verified. A repair that cannot produce a patch at all (no deterministic
    # fixer applies, or --no-model forbids the model that would have proposed one)
    # concluded without a candidate -- that is unresolved, not failed. A candidate
    # that violates the diff policy is rejected there. Both edges were missing and
    # crashed the run by attempting them illegally.
    "patching": {"verifying", "rejected", "failed", "cancelled", "timed_out", "preparing", "unresolved"},
    # "verified"/"stale" are reachable straight from verifying: the origin
    # rescan is skippable, so verification can conclude without the rescanning
    # step ever running.
    "verifying": {"rescanning", "verified", "stale", "revision_pending", "rejected", "failed", "cancelled", "timed_out", "unresolved", "preparing"},
    "rescanning": {"verified", "revision_pending", "rejected", "failed", "cancelled", "timed_out", "unresolved", "preparing"},
    "revision_pending": {"patching", "cancelled", "unresolved"},
    "verified": set(),
    "rejected": {"queued", "preparing"},
    "unresolved": {"queued", "preparing"},
    "cancelled": set(),
    "failed": {"queued", "preparing"},
    "timed_out": {"queued", "preparing"},
    "needs_human_review": {"diagnosing", "cancelled"},
    "stale": {"preparing"},
}


def can_transition(current: str, target: str) -> bool:
    return target in VALID_TRANSITIONS.get(current, set())


def transition(current: str, target: str) -> str:
    if not can_transition(current, target):
        raise ValueError(f"invalid repair task transition: {current} -> {target}")
    return target