"""Guard the exact, reviewed Gitleaks false-positive baseline."""

from pathlib import Path

EXPECTED_FINGERPRINTS = frozenset(
    {
        "434aeb222489d59a97f12d07173b365facfdb29d:reports/audit-security.md:generic-api-key:268",
        "434aeb222489d59a97f12d07173b365facfdb29d:reports/audit-security.md:gcp-api-key:270",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:32",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:41",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:50",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:59",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:66",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/fixtures/scanner_samples/detect_secrets_results.json:gcp-api-key:66",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/unit/test_redaction_patterns.py:gcp-api-key:29",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/unit/test_redaction_patterns.py:gcp-api-key:30",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/unit/test_redaction_patterns.py:gcp-api-key:79",
        "434aeb222489d59a97f12d07173b365facfdb29d:tests/unit/test_redaction_patterns.py:gcp-api-key:84",
        "b392012ab93b432b8b96736a740447222bde2a0b:tests/unit/test_sandbox.py:generic-api-key:174",
        "089c2d7ebdd233e700ec7d15f2194d51d5b3a56e:tests/unit/test_redaction_patterns.py:generic-api-key:62",
        "87ed0534085eb6c13f478d29adb0e6fd1141bfc7:tests/unit/test_render_redaction.py:generic-api-key:24",
        "cdc1a267215ca299b8c7aac6ede884419e1e22af:tests/unit/test_sandbox.py:generic-api-key:198",
        # 2026-12-15 squash-history duplicate copies (see docs/gitleaks-baseline.md)
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/reports/audit-security.md:gcp-api-key:270",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/reports/audit-security.md:generic-api-key:268",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:32",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:41",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:50",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:59",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:66",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/unit/test_redaction_patterns.py:gcp-api-key:29",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/unit/test_redaction_patterns.py:gcp-api-key:30",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/unit/test_redaction_patterns.py:gcp-api-key:79",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/unit/test_redaction_patterns.py:gcp-api-key:84",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-integration/tests/unit/test_sandbox.py:generic-api-key:174",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/reports/audit-security.md:gcp-api-key:270",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/reports/audit-security.md:generic-api-key:268",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:32",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:41",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:50",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:59",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/fixtures/scanner_samples/detect_secrets_results.json:generic-api-key:66",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/unit/test_redaction_patterns.py:gcp-api-key:29",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/unit/test_redaction_patterns.py:gcp-api-key:30",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/unit/test_redaction_patterns.py:gcp-api-key:79",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/unit/test_redaction_patterns.py:gcp-api-key:84",
        "b9d549211dc2992a0f934d298417376947f43a07:CodeMend-main/tests/unit/test_sandbox.py:generic-api-key:174",
        "e426f2673ee5532a2cbe042c8da7a0614602a6a1:codrabitt-clone/k8s/secret.yaml:generic-api-key:10",
        "e426f2673ee5532a2cbe042c8da7a0614602a6a1:codrabitt-clone/k8s/secret.yaml:generic-api-key:11",
        "e426f2673ee5532a2cbe042c8da7a0614602a6a1:codrabitt-clone/k8s/secret.yaml:generic-api-key:12",
        "e426f2673ee5532a2cbe042c8da7a0614602a6a1:codrabitt-clone/k8s/secret.yaml:kubernetes-secret-yaml:2",
    }
)


def test_gitleaks_baseline_is_exact_and_fingerprint_scoped() -> None:
    entries = [
        line.strip()
        for line in Path(".gitleaksignore").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    assert len(entries) == len(EXPECTED_FINGERPRINTS)
    assert frozenset(entries) == EXPECTED_FINGERPRINTS
    assert all(entry.count(":") == 3 for entry in entries)
