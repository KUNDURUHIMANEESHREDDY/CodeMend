"""Repair policy evaluation."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only, no runtime import cycle
    from autofix_os.config.schema import AutoFixConfig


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

def policy_digest(config: AutoFixConfig) -> str:
    """SHA-256 digest of the effective, secrets-redacted policy.

    Spec 14.1 records a policy digest on every run so a report can be tied to
    the exact configuration that produced it. The digest is taken over the
    *redacted* dump: a credential must not be recoverable from a hash that is
    printed in reports and stored in the database.

    Stable across key order and across ``None`` values, so two runs on the same
    effective policy agree even when one of them spelled a default out.
    """
    from autofix_os.config.redaction import redact_dict, strip_none_values

    payload: dict[str, Any] = strip_none_values(redact_dict(config.model_dump(mode="json")))
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
