"""SARIF 2.1.0 rendering of advisory PR-review findings.

Used by ``codemend review --format sarif`` so review results can be uploaded
to code-scanning surfaces without any network side effects. Heuristic
findings are reported at ``warning`` level and the tool driver is marked as
not an official GitHub Action so consumers do not over-trust it.
"""

from __future__ import annotations

from typing import Any

from autofix_os.github.pr_review import REVIEW_RULES, ReviewReport


def review_report_to_sarif(report: ReviewReport) -> dict[str, Any]:
    rules = [
        {
            "id": rule.rule_id,
            "name": rule.title,
            "shortDescription": {"text": rule.title},
            "fullDescription": {"text": rule.explanation},
            "defaultConfiguration": {"level": "warning"},
            "properties": {
                "precision": "low",
                "severity": rule.severity,
                "tags": ["security", "heuristic"],
            },
        }
        for rule in REVIEW_RULES
    ]
    results = [
        {
            "ruleId": finding.rule_id,
            "level": "warning",
            "message": {"text": f"{finding.title}. {finding.explanation}"},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": finding.path},
                        "region": {"startLine": finding.line},
                    }
                }
            ],
            "partialFingerprints": {"codemendReview/v1": finding.fingerprint},
        }
        for finding in report.findings
    ]
    return {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "CodeMend advisory review",
                        "informationUri": "https://github.com/KUNDURUHIMANEESHREDDY/CodeMend",
                        "rules": rules,
                    }
                },
                "results": results,
                "properties": {
                    "repository": report.repository,
                    "prNumber": report.number,
                    "headSha": report.head_sha,
                    "incompleteFiles": report.incomplete_files,
                },
            }
        ],
    }
