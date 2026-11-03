# Gitleaks full-history baseline

The root `.gitleaksignore` contains **12 exact finding fingerprints** confirmed in the main-branch Security run [#41458915267](https://github.com/KUNDURUHIMANEESHREDDY/autofix-os/actions/runs/41458915267) on 2026-11-02.

These are narrow, reviewed false positives from deterministic test/audit material:

- `reports/audit-security.md`: synthetic credential examples used to document the redaction audit.
- `tests/fixtures/scanner_samples/detect_secrets_results.json`: one-way hashes in a scanner-output fixture; no raw credential values are stored in these fields.
- `tests/unit/test_redaction_patterns.py`: synthetic credential-shaped strings required to exercise redaction rules.
- `tests/unit/test_sandbox.py`: a synthetic GitHub-token-shaped string used to verify command-output redaction.

The allowlist is fingerprint-specific. It does **not** exclude any path, file, rule, or credential pattern globally. New findings remain blocking. Do not add fingerprints until the exact finding has been reviewed and classified; rotate/revoke any real credential rather than allowlisting it.

The Security workflow runs both the PR-aware Gitleaks Action and a pinned Gitleaks CLI full-history scan. The latter verifies that this baseline is effective on pull requests before it can affect the protected main branch.
