"""SARIF 2.1.0 rendering of advisory PR-review findings.

Used by ``codemend review --format sarif`` so review results can be uploaded
to code-scanning surfaces without any network side effects. Heuristic
findings are reported at ``warning`` level and the tool driver is marked as
not an official GitHub Action so consumers do not over-trust it.
"""

from __future__ import annotations

from typing import Any

from autofix_os.github.pr_review import ReviewReport

_RULES: dict[str, tuple[str, str]] = {
    "python-eval": (
        "Dynamic Python evaluation",
        "This added Python line invokes eval(); verify its input is trusted.",
    ),
    "python-shell": (
        "Shell command execution",
        "This added Python line enables shell execution; check how arguments are built.",
    ),
    "python-mutable-default": (
        "Shared mutable default argument",
        "A mutable literal default may unintentionally share state across calls.",
    ),
    "python-bare-except": (
        "Overly broad exception handler",
        "A bare except also catches interruption and exit signals.",
    ),
    "python-duplicate-dict-key": (
        "Duplicate literal dictionary key",
        "A repeated literal key replaces the earlier value.",
    ),
    "javascript-eval": (
        "Dynamic JavaScript evaluation",
        "This added JavaScript/TypeScript line invokes eval(); confirm the input is trusted.",
    ),
}


def review_report_to_sarif(report: ReviewReport) -> dict[str, Any]:
    rules = [
        {
            "id": rule_id,
            "name": help_title,
            "shortDescription": {"text": help_title},
            "fullDescription": {"text": help_text},
            "defaultConfiguration": {"level": "warning"},
            "properties": {"precision": "low", "tags": ["heuristic"]},
        }
        for rule_id, (help_title, help_text) in _RULES.items()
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
                    "omittedFindings": report.omitted_findings,
                },
            }
        ],
    }
