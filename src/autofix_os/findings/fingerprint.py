"""Fingerprinting and rule-family normalization for finding de-duplication.

Spec section 5.3 requires a stable ``fingerprint`` derived from "normalized
scanner/rule/path/symbol/evidence signature, excluding unstable absolute paths",
and requires de-duplication to *preserve provenance*: two scanners reporting the
same underlying problem may be grouped, but every source observation stays
available (see :class:`autofix_os.db.models.FindingEvidence`).

Grouping key
------------
``fingerprint = sha256(repository | rule_family | path | start_line | title)``

``rule_family`` is produced by :func:`normalize_rule_family`. Rules that are
known to describe the same defect across tools collapse onto one family (for
example Bandit ``B105`` and Ruff ``S105`` both mean "hardcoded password"), while
unknown rules stay namespaced by scanner so two unrelated rules that happen to
share a code can never be merged by accident. Severity and confidence are
deliberately excluded so a re-scan of unchanged code matches.
"""

from __future__ import annotations

import hashlib
import re

#: Cross-scanner equivalences: (scanner, rule_id) -> shared family.
_FAMILY_ALIASES: dict[tuple[str, str], str] = {
    ("bandit", "B105"): "secret.hardcoded-password",
    ("bandit", "B106"): "secret.hardcoded-password",
    ("bandit", "B107"): "secret.hardcoded-password",
    ("ruff", "S105"): "secret.hardcoded-password",
    ("ruff", "S106"): "secret.hardcoded-password",
    ("ruff", "S107"): "secret.hardcoded-password",
    ("bandit", "B301"): "deserialization.pickle",
    ("ruff", "S301"): "deserialization.pickle",
    ("bandit", "B324"): "crypto.weak-hash",
    ("ruff", "S324"): "crypto.weak-hash",
    ("bandit", "B602"): "execution.shell-true",
    ("ruff", "S602"): "execution.shell-true",
    ("bandit", "B506"): "yaml.unsafe-load",
    ("ruff", "S506"): "yaml.unsafe-load",
}

#: Secret detectors are compared across tools by detector family.
_SECRET_FAMILIES: dict[str, str] = {
    "AWS Access Key": "secret.aws-access-key",
    "AWSKeyDetector": "secret.aws-access-key",
    "SECRET_AWS_KEY": "secret.aws-access-key",
    "GitHub Token": "secret.github-token",
    "SECRET_GITHUB_TOKEN": "secret.github-token",
    "Private Key": "secret.private-key",
    "SECRET_PRIVATE_KEY": "secret.private-key",
    "Secret Keyword": "secret.keyword-assignment",
    "SECRET_GENERIC_TOKEN": "secret.keyword-assignment",
}

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(value: str) -> str:
    return _SLUG_RE.sub("-", value.strip().lower()).strip("-")


def normalize_rule_family(
    scanner_name: str,
    rule_id: str,
    title: str | None = None,
    symbol: str | None = None,
) -> str:
    """Canonical rule family used to group equivalent findings across scanners."""
    scanner = (scanner_name or "unknown").strip().lower()
    rule = (rule_id or "unknown").strip()
    alias = _FAMILY_ALIASES.get((scanner, rule))
    if alias:
        return alias

    if scanner == "detect-secrets" or rule.startswith("DS_"):
        detector = (symbol or title or rule).replace("Potential secret detected", "").strip(" ()")
        mapped = _SECRET_FAMILIES.get(symbol or "") or _SECRET_FAMILIES.get(detector)
        if mapped:
            return mapped
        return f"secret.{_slug(detector or rule)}"

    if scanner == "pip-audit":
        package = _slug(symbol or "unknown-package")
        return f"dependency.{package}.{_slug(rule)}"

    if scanner == "secrets-regex":
        mapped = _SECRET_FAMILIES.get(rule)
        if mapped:
            return mapped
        return f"secret.{_slug(rule)}"

    return f"{scanner}.{_slug(rule) or 'unknown'}"


def compute_fingerprint(
    repository_id: str,
    rule_id: str,
    file_path: str | None,
    start_line: int | None,
    title: str | None = None,
) -> str:
    """Stable fingerprint for a finding.

    ``rule_id`` is the *rule family* (see :func:`normalize_rule_family`);
    severity/confidence are excluded so re-scans match. Callers must pass a
    repo-relative POSIX path -- absolute paths would make the fingerprint
    machine-specific.
    """
    normalised_path = (file_path or "").replace("\\", "/").strip()
    # A "./"-prefixed or root-anchored path must fingerprint identically to its
    # plain repo-relative form, otherwise the same defect can be reported twice.
    while normalised_path.startswith("./"):
        normalised_path = normalised_path[2:]
    normalised_path = normalised_path.lstrip("/")
    parts = [repository_id, rule_id, normalised_path, str(start_line or 0), (title or "").strip().lower()]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
