"""Diagnosis engine: gathers evidence, sanitizes context, and queries LLM for structured diagnosis."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from autofix_os.llm.llm import (
    BudgetConfig,
    DataSharingPolicy,
    LLMProvider,
    sanitize_context_for_prompt,
    validate_model_output,
)
from autofix_os.schemas.diagnosis import DiagnosisReport, FindingAssessment, RootCauseAnalysis


class DiagnosisEngine:
    def __init__(
        self,
        llm_provider: LLMProvider,
        policy: DataSharingPolicy | None = None,
        budget: BudgetConfig | None = None,
    ):
        self.llm_provider = llm_provider
        self.policy = policy or DataSharingPolicy()
        self.budget = budget or BudgetConfig()

    def diagnose_finding(
        self,
        finding: Any,
        repo_path: Path | None = None,
        code_context: dict[str, str] | None = None,
    ) -> DiagnosisReport:
        context_files: dict[str, str] = {}
        if code_context:
            context_files.update(code_context)

        # Automatically load finding file if available
        finding_path = getattr(finding, "path", None) or getattr(finding, "file_path", None)
        line_start = getattr(finding, "line_start", None) or getattr(finding, "start_line", None)
        if finding_path and repo_path:
            full_path = repo_path / finding_path
            if full_path.exists() and full_path.is_file():
                try:
                    context_files[str(finding_path)] = full_path.read_text(
                        encoding="utf-8", errors="replace"
                    )
                except Exception:
                    pass

        # Sanitize code context according to data governance policy
        sanitized_context = sanitize_context_for_prompt(context_files, policy=self.policy)

        context_repr = ""
        for p, content in sanitized_context.items():
            context_repr += f"\n--- File: {p} ---\n{content}\n"

        prompt = f"""You are AutoFix OS Diagnosis Agent.
Analyze the following code defect/vulnerability finding and provide a structured diagnosis.

Finding Details:
- ID: {getattr(finding, 'id', 'unknown')}
- Rule ID: {getattr(finding, 'rule_id', 'unknown')}
- Category: {getattr(finding, 'category', 'unknown')}
- Title: {getattr(finding, 'title', 'unknown')}
- Severity: {getattr(finding, 'severity', 'unknown')}
- Path: {finding_path or 'unknown'}
- Line: {line_start or 'unknown'}
- Description: {getattr(finding, 'description', 'No description')}

Code Context:
{context_repr or 'No code context provided.'}

Instructions:
1. Determine whether the finding is valid, a false positive, or has insufficient evidence.
2. If valid, describe the root cause, failure mechanism, affected components/files/symbols.
3. Provide confidence score (0.0 to 1.0) and supporting evidence.
4. Recommend next action ('proceed_to_plan', 'dismiss_false_positive', 'request_more_information').
"""

        # Check if provider supports high-level generate_structured
        if hasattr(self.llm_provider, "generate_structured"):
            resp = self.llm_provider.generate_structured(
                prompt=prompt,
                schema=DiagnosisReport,
                budget=self.budget,
                policy=self.policy,
            )
            return resp.parsed

        # Fallback to complete_structured
        raw = self.llm_provider.complete_structured(
            prompt,
            DiagnosisReport.model_json_schema(),
            max_tokens=self.budget.max_tokens,
            timeout=int(self.budget.timeout_seconds),
        )
        return validate_model_output(raw, DiagnosisReport)
