"""Finding lifecycle state machine."""

from __future__ import annotations

VALID_TRANSITIONS = {
    "discovered": {"triaged", "suppressed"},
    "triaged": {"diagnosing", "suppressed"},
    "diagnosing": {"ready_to_patch", "needs_human_review", "suppressed", "false_positive"},
    "ready_to_patch": {"patching"},
    "patching": {"verifying"},
    "verifying": {"verified", "revision_pending", "needs_human_review", "unresolved"},
    "revision_pending": {"patching"},
    "verified": {"resolved"},
    "resolved": set(),
    "unresolved": {"discovered"},  # reopen on new evidence
    "false_positive": set(),
    "suppressed": set(),
    "needs_human_review": {"diagnosing"},
}


def can_transition(current: str, target: str) -> bool:
    return target in VALID_TRANSITIONS.get(current, set())


def transition(current: str, target: str) -> str:
    if not can_transition(current, target):
        raise ValueError(f"invalid transition: {current} -> {target}")
    return target