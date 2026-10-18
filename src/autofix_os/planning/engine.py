"""Planning engine: converts structured diagnosis into an actionable repair plan and verification steps."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from autofix_os.llm.llm import (
    BudgetConfig,
    DataSharingPolicy,
    LLMProvider,
    validate_model_output,
)
from autofix_os.schemas.diagnosis import DiagnosisReport
from autofix_os.schemas.planning import PlannedFileChange, RepairPlan, VerificationStep


class PlanningEngine:
    def __init__(
        self,
        llm_provider: LLMProvider,
        policy: DataSharingPolicy | None = None,
        budget: BudgetConfig | None = None,
    ):
        self.llm_provider = llm_provider
        self.policy = policy or DataSharingPolicy()
        self.budget = budget or BudgetConfig()

    def create_repair_plan(
        self,
        diagnosis: DiagnosisReport,
        finding: Any,
        repo_path: Path | None = None,
    ) -> RepairPlan:
        finding_path = getattr(finding, "path", None) or getattr(finding, "file_path", None)
        line_start = getattr(finding, "line_start", None) or getattr(finding, "start_line", None)
        prompt = f"""You are AutoFix OS Planning Agent.
Based on the following verified diagnosis, create a minimal, safe, and structured repair plan.

Finding Details:
- ID: {getattr(finding, 'id', 'unknown')}
- Rule ID: {getattr(finding, 'rule_id', 'unknown')}
- Path: {finding_path or 'unknown'}
- Line: {line_start or 'unknown'}

Diagnosis Summary:
- Assessment: {diagnosis.assessment.value}
- Confidence: {diagnosis.confidence}
- Explanation: {diagnosis.explanation}
- Root Cause: {diagnosis.root_cause.summary if diagnosis.root_cause else 'N/A'}
- Failure Mechanism: {diagnosis.root_cause.failure_mechanism if diagnosis.root_cause else 'N/A'}
- Affected Files: {diagnosis.root_cause.affected_files if diagnosis.root_cause else []}

Instructions:
1. Formulate a minimal repair strategy focused strictly on the root cause.
2. Specify planned file changes (file_path, change_type, description, estimated_lines_changed).
3. Specify verification steps required to validate the fix before accepting:
   - Must include originating scanner rescan
   - Must include applicable tests
   - Must check diff policy
4. Identify potential side effects and rollback criteria.
5. Estimate overall risk ('low', 'medium', 'high').
"""

        if hasattr(self.llm_provider, "generate_structured"):
            resp = self.llm_provider.generate_structured(
                prompt=prompt,
                schema=RepairPlan,
                budget=self.budget,
                policy=self.policy,
            )
            plan = resp.parsed
        else:
            raw = self.llm_provider.complete_structured(
                prompt,
                RepairPlan.model_json_schema(),
                max_tokens=self.budget.max_tokens,
                timeout=int(self.budget.timeout_seconds),
            )
            plan = validate_model_output(raw, RepairPlan)

        # Ensure verification plan has minimum required checks if omitted
        check_types = {step.check_type for step in plan.verification_plan}
        if "scanner_rescan" not in check_types:
            plan.verification_plan.append(
                VerificationStep(
                    step_name="scanner_rescan",
                    check_type="scanner_rescan",
                    required=True,
                    description=f"Rescan repository with scanner for rule {getattr(finding, 'rule_id', '')}",
                )
            )
        if "diff_policy" not in check_types:
            plan.verification_plan.append(
                VerificationStep(
                    step_name="diff_policy",
                    check_type="diff_policy",
                    required=True,
                    description="Validate changed files count and patch size limits",
                )
            )

        return plan
