# Gitleaks full-history baseline

The root `.gitleaksignore` contains **13 exact finding fingerprints** already present on the backup-recovery integration branch. The entries correspond to reviewed synthetic credential examples and scanner-output fixtures:

- `reports/audit-security.md`: synthetic credential examples documenting the redaction audit.
- `tests/fixtures/scanner_samples/detect_secrets_results.json`: one-way hashes in scanner output; no raw credential values are stored in these fields.
- `tests/unit/test_redaction_patterns.py`: synthetic credential-shaped strings required to exercise redaction rules, including the Google API-key-shaped fixture in `test_redact_obj_redacts_nested_evidence` (line 84).
- `tests/unit/test_sandbox.py`: a synthetic GitHub-token-shaped string used to verify command-output redaction.

The baseline is fingerprint-specific. It does **not** exclude any path, file, rule, or credential pattern globally. New findings remain blocking. Do not add fingerprints until each finding has been reviewed; rotate or revoke any real credential rather than allowlisting it.

The Security workflow runs the PR-aware Gitleaks Action and a pinned Gitleaks CLI full-history scan. The full-history scan verifies the existing baseline on this backup-recovery stack before integration.
