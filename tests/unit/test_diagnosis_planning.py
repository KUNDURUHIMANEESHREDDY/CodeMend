"""Unit tests for diagnosis and planning schemas and engines."""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from autofix_os.diagnosis.engine import DiagnosisEngine
from autofix_os.findings.models import Finding
from autofix_os.llm.llm import FakeLLMProvider
from autofix_os.planning.engine import PlanningEngine
from autofix_os.schemas.diagnosis import DiagnosisReport, FindingAssessment, RootCauseAnalysis
from autofix_os.schemas.outcome import OutcomeSummary
from autofix_os.schemas.planning import PlannedFileChange, RepairPlan, VerificationStep
from autofix_os.schemas.tools import (
    InspectDiffRequest,
    ProposePatchRequest,
    ReadFileRequest,
    RunApprovedCheckRequest,
    SearchCodeRequest,
)


def test_diagnosis_report_schema_validation():
    report = DiagnosisReport(
        finding_id="f-123",
        rule_id="SECRET-KEY",
        assessment=FindingAssessment.VALID,
        confidence=0.95,
        root_cause=RootCauseAnalysis(
            summary="Hardcoded API secret in code",
            failure_mechanism="Key exposed directly in source file",
            affected_components=["auth_module"],
            affected_files=["src/auth.py"],
            affected_symbols=["API_SECRET"],
        ),
        explanation="Secret key is committed to source control and needs environment variable lookup.",
        supporting_evidence=["Found pattern 'sk-...' on line 12"],
        recommended_action="proceed_to_plan",
    )
    assert report.assessment == FindingAssessment.VALID
    assert report.confidence == 0.95
    assert len(report.root_cause.affected_files) == 1
    # Check serialization
    json_data = report.model_dump()
    assert json_data["finding_id"] == "f-123"


def test_diagnosis_report_false_positive_schema():
    report = DiagnosisReport(
        finding_id="f-456",
        rule_id="B101",
        assessment=FindingAssessment.FALSE_POSITIVE,
        confidence=0.99,
        explanation="Assert is in test code where it is standard and safe.",
        supporting_evidence=["File is under tests/ directory"],
        recommended_action="dismiss_false_positive",
    )
    assert report.assessment == FindingAssessment.FALSE_POSITIVE
    assert report.root_cause is None
    assert report.recommended_action == "dismiss_false_positive"


def test_repair_plan_schema_validation():
    plan = RepairPlan(
        plan_id="p-1",
        finding_id="f-123",
        strategy="Replace hardcoded secret with os.environ.get",
        rationale="Eliminates credential exposure while maintaining configuration capability.",
        proposed_changes=[
            PlannedFileChange(
                file_path="src/auth.py",
                change_type="modify",
                description="Change API_KEY assignment to read from env",
                estimated_lines_changed=3,
            )
        ],
        verification_plan=[
            VerificationStep(
                step_name="secret_rescan",
                check_type="scanner_rescan",
                required=True,
                description="Verify secret scanner no longer detects hardcoded key",
            ),
            VerificationStep(
                step_name="unit_tests",
                check_type="unit_test",
                command="python -m pytest",
                required=True,
            ),
            VerificationStep(
                step_name="diff_policy",
                check_type="diff_policy",
                required=True,
            ),
        ],
        potential_side_effects=["Environment variable must be supplied in deployment"],
        rollback_criteria=["Any existing unit test breaks"],
        estimated_risk="low",
    )
    assert len(plan.proposed_changes) == 1
    assert len(plan.verification_plan) == 3
    assert plan.estimated_risk == "low"


def test_tool_request_schemas():
    rf = ReadFileRequest(file_path="src/main.py", offset=10, limit=50)
    assert rf.file_path == "src/main.py"
    assert rf.limit == 50

    sc = SearchCodeRequest(query="def authenticate")
    assert sc.query == "def authenticate"

    pp = ProposePatchRequest(diff="--- a\n+++ b", summary="Fixes typo")
    assert pp.diff.startswith("---")

    run_check = RunApprovedCheckRequest(check_name="unit_tests", arguments=["-k", "test_auth"])
    assert run_check.check_name == "unit_tests"


def test_outcome_summary_schema():
    outcome = OutcomeSummary(
        task_id="t-1",
        attempt_id="a-1",
        status="verified",
        changed_files=["src/auth.py"],
        diff_hash="abc123hash",
        checks_summary={"unit_tests": "passed", "secret_rescan": "passed"},
        reason="verification=verified",
        cost_cents=0.05,
        tokens_used=420,
    )
    assert outcome.status == "verified"
    assert len(outcome.changed_files) == 1


def test_diagnosis_engine_execution():
    finding = Finding(
        id="f-test-1",
        repository_id="r-1",
        rule_id="SECRET001",
        category="security",
        title="Hardcoded API secret",
        severity="high",
        confidence="high",
        fingerprint="fp-test-1",
        source_scanner="secrets",
        file_path="src/config.py",
        start_line=5,
    )

    expected_resp = {
        "finding_id": "f-test-1",
        "rule_id": "SECRET001",
        "assessment": "valid",
        "confidence": 0.92,
        "root_cause": {
            "summary": "Secret string literal assigned directly",
            "failure_mechanism": "Plaintext token embedded in source",
            "affected_components": ["config"],
            "affected_files": ["src/config.py"],
            "affected_symbols": ["API_KEY"],
        },
        "explanation": "High confidence API key exposure.",
        "supporting_evidence": ["Line 5 has API_KEY='sk-...'"],
        "recommended_action": "proceed_to_plan",
    }

    provider = FakeLLMProvider(response=expected_resp)
    engine = DiagnosisEngine(llm_provider=provider)

    with tempfile.TemporaryDirectory() as tmp_dir:
        repo_path = Path(tmp_dir)
        (repo_path / "src").mkdir()
        (repo_path / "src" / "config.py").write_text("API_KEY = 'sk-12345'\n")

        report = engine.diagnose_finding(finding=finding, repo_path=repo_path)
        assert isinstance(report, DiagnosisReport)
        assert report.assessment == FindingAssessment.VALID
        assert report.finding_id == "f-test-1"
        assert report.root_cause is not None
        assert report.root_cause.summary == "Secret string literal assigned directly"


def test_planning_engine_execution():
    finding = Finding(
        id="f-test-1",
        repository_id="r-1",
        rule_id="SECRET001",
        category="security",
        title="Hardcoded API secret",
        severity="high",
        confidence="high",
        fingerprint="fp-test-1",
        source_scanner="secrets",
        file_path="src/config.py",
        start_line=5,
    )
    diagnosis = DiagnosisReport(
        finding_id="f-test-1",
        rule_id="SECRET001",
        assessment=FindingAssessment.VALID,
        confidence=0.9,
        explanation="Secret key in config.py",
        recommended_action="proceed_to_plan",
    )

    expected_plan = {
        "plan_id": "plan-123",
        "finding_id": "f-test-1",
        "strategy": "Load secret from os.environ",
        "rationale": "Safely reads secret at runtime without storing in repo.",
        "proposed_changes": [
            {
                "file_path": "src/config.py",
                "change_type": "modify",
                "description": "Use os.environ.get",
                "estimated_lines_changed": 2,
            }
        ],
        "verification_plan": [
            {
                "step_name": "scanner_rescan",
                "check_type": "scanner_rescan",
                "required": True,
                "description": "Verify scanner no longer flags config.py",
            }
        ],
        "potential_side_effects": [],
        "rollback_criteria": ["Environment variable missing in production"],
        "estimated_risk": "low",
    }

    provider = FakeLLMProvider(response=expected_plan)
    engine = PlanningEngine(llm_provider=provider)

    plan = engine.create_repair_plan(diagnosis=diagnosis, finding=finding)
    assert isinstance(plan, RepairPlan)
    assert plan.plan_id == "plan-123"
    assert len(plan.proposed_changes) == 1
    assert plan.proposed_changes[0].file_path == "src/config.py"
