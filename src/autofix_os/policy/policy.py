"""Repair policy evaluation."""

from __future__ import annotations

HIGH_RISK_CATEGORIES = {"auth", "crypto", "secrets", "migration", "ci", "deploy", "infra"}


def is_high_risk(category: str, changed_paths: list[str]) -> bool:
    if category.lower() in HIGH_RISK_CATEGORIES:
        return True
    for p in changed_paths:
        low = p.lower()
        if any(tok in low for tok in (".github/workflows", "auth", "secret", "migration", "deploy")):
            return True
    return False


def eligible_for_autorepair(finding_category: str, confidence: str, severity: str, allowlist: list[str]) -> bool:
    if confidence not in ("high",):
        return False
    if finding_category not in allowlist:
        return False
    return not is_high_risk(finding_category, [])