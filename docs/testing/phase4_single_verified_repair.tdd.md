# Phase 4 TDD Evidence Report: Single Verified Repair

## 1. Source Scope & Acceptance Criteria
- **Objective:** Phase 4 — Provider-independent LLM integration + diagnosis/plan schemas + regression proof.
- **Specification:** AutoFix OS Production Spec Section 14 (LLM Integration & Data Governance) and Phase 4 Gate (lines 949–958).
- **Core Gate:**
  1. A controlled known bug is detected, repaired, and verified.
  2. A deliberately bad patch is rejected across multiple failure modes (broken tests, unfixed vulnerability, diff policy violation, newly introduced secrets).
  3. Required skipped or inconclusive checks strictly prevent `verified` status (yielding `inconclusive` or `partially_verified`, never `verified`).
  4. The user's original repository working tree remains 100% byte-for-byte unchanged (including dirty unstaged edits, staged modifications, and untracked files).

---

## 2. Implemented Subsystems & Modules

### 2.1 Provider-Independent LLM Integration (`src/autofix_os/llm/`)
- `LLMProvider` Protocol with `complete_structured` and `generate_structured`.
- `BudgetConfig` enforcing token limits, request timeouts, cost budgets, and bounded retries.
- `DataSharingPolicy` enforcing external provider restrictions, path-based exclusions (`.env*`, `*.pem`, `*.key`, `secrets/*`), and automated secret token redaction in prompt context.
- `FallbackLLMProvider` for transparent failover when primary provider hits quota or rate limits.
- `FakeLLMProvider` test double supporting mock responses, call tracking, and simulated rate-limiting.

### 2.2 Diagnosis & Repair Plan Schemas (`src/autofix_os/schemas/`, `diagnosis/`, `planning/`)
- `DiagnosisReport`: finding validity assessment (`valid`, `false_positive`, `insufficient_evidence`), root-cause analysis, failure mechanism, affected files/symbols, confidence score, and recommended action.
- `RepairPlan`: strategy, rationale, planned file changes, verification steps, potential side effects, and rollback criteria.
- `OutcomeSummary`: task outcome, check summary, changed files, diff hash, and token/cost metrics.
- Tool schemas: `ReadFileRequest`, `SearchCodeRequest`, `ProposePatchRequest`, `InspectDiffRequest`, `RunApprovedCheckRequest`.
- `DiagnosisEngine` & `PlanningEngine`: prompt synthesis, context sanitization, and structured Pydantic output validation.

### 2.3 Narrow Patch Tools & Diff Policy (`src/autofix_os/patching/`)
- `DiffPolicy`: file count limits (`max_changed_files <= 20`), diff line limits, and disallowed path protection.
- Patch tools: `read_file`, `search_code`, `propose_patch`, and `inspect_diff` strictly sandboxed to isolated worktrees via `safe_relative_path`.

### 2.4 Repair Orchestration & Gate (`src/autofix_os/orchestration/repair_executor.py`, `verification/gate.py`)
- Automated lifecycle: `queued -> preparing -> diagnosing -> planned -> patching -> verifying -> rescanning -> verified | rejected | unresolved`.
- Multi-layer verification checks: unit tests, originating scanner rescan, credential regression scan, and diff policy checks.
- Gate evaluation: empty or skipped/inconclusive required checks strictly yield `inconclusive`, preventing `verified`.

---

## 3. Test Guarantees & Verification Matrix

| # | What is Guaranteed | Test File & Target | Test Type | Result | Evidence Command |
|---|--------------------|---------------------|-----------|--------|------------------|
| 1 | Low-level and high-level structured LLM completions with budget enforcement | `tests/unit/test_llm.py::test_fake_llm_provider_with_typed_response` | unit | PASS | `python -m pytest tests/unit/test_llm.py` |
| 2 | Output validation rejects invalid schemas and field boundaries | `tests/unit/test_llm.py::test_validate_model_output_success_and_failure` | unit | PASS | `python -m pytest tests/unit/test_llm.py` |
| 3 | Token and cost budget exhaustion raises `BudgetExceededError` | `tests/unit/test_llm.py::test_budget_enforcement_token_limit` | unit | PASS | `python -m pytest tests/unit/test_llm.py` |
| 4 | Transient provider rate limits trigger bounded retries with backoff | `tests/unit/test_llm.py::test_bounded_retries_on_transient_error` | unit | PASS | `python -m pytest tests/unit/test_llm.py` |
| 5 | Secondary provider fallback succeeds with audit metadata | `tests/unit/test_llm.py::test_fallback_provider_when_primary_fails` | unit | PASS | `python -m pytest tests/unit/test_llm.py` |
| 6 | Data policy blocks external providers and sanitizes secrets and excluded paths | `tests/unit/test_llm.py::test_sanitize_context_for_prompt_path_exclusions_and_secrets` | unit | PASS | `python -m pytest tests/unit/test_llm.py` |
| 7 | Diagnosis and repair plan schemas validate and serialize properly | `tests/unit/test_diagnosis_planning.py::test_diagnosis_report_schema_validation` | unit | PASS | `python -m pytest tests/unit/test_diagnosis_planning.py` |
| 8 | Diagnosis and Planning engines produce validated domain reports | `tests/unit/test_diagnosis_planning.py::test_diagnosis_engine_execution` | unit | PASS | `python -m pytest tests/unit/test_diagnosis_planning.py` |
| 9 | Path traversal attempts in patch tools are rejected with `PathSafetyError` | `tests/unit/test_patching_tools.py::test_read_file_rejects_path_traversal` | unit | PASS | `python -m pytest tests/unit/test_patching_tools.py` |
| 10 | Diff policy rejects patches touching `.env` or > 20 files | `tests/unit/test_patching_tools.py::test_diff_policy_rejects_disallowed_paths` | unit | PASS | `python -m pytest tests/unit/test_patching_tools.py` |
| 11 | **Regression Proof 1:** Controlled known bug fixed, verified, and recorded via API | `tests/integration/test_phase4_regression_proofs.py::test_controlled_known_bug_fixed_and_verified` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 12 | **Regression Proof 2A:** Patch breaking unit tests is strictly rejected | `tests/integration/test_phase4_regression_proofs.py::test_deliberately_bad_patch_rejected_test_regression` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 13 | **Regression Proof 2B:** Patch leaving originating vulnerability is strictly rejected | `tests/integration/test_phase4_regression_proofs.py::test_deliberately_bad_patch_rejected_unfixed_vulnerability` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 14 | **Regression Proof 2C:** Diff policy violations are rejected immediately | `tests/integration/test_phase4_regression_proofs.py::test_deliberately_bad_patch_rejected_diff_policy_violation` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 15 | **Regression Proof 2D:** Patch introducing newly leaked secrets is strictly rejected | `tests/integration/test_phase4_regression_proofs.py::test_deliberately_bad_patch_rejected_introduces_new_secret` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 16 | **Regression Proof 3A:** Required skipped check prevents verified status | `tests/integration/test_phase4_regression_proofs.py::test_required_skipped_check_prevents_verified_in_executor` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 17 | **Regression Proof 3B:** Non-required inconclusive check yields `partially_verified` | `tests/integration/test_phase4_regression_proofs.py::test_non_required_inconclusive_check_yields_partially_verified` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 18 | **Regression Proof 4:** Working tree with unstaged, staged, and untracked files remains 100% byte-for-byte unchanged | `tests/integration/test_phase4_regression_proofs.py::test_original_working_tree_immutability` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |
| 19 | **Regression Proof 5:** False-positive diagnosis routes safely to `needs_human_review` | `tests/integration/test_phase4_regression_proofs.py::test_diagnosis_false_positive_routes_to_human_review` | integration | PASS | `python -m pytest tests/integration/test_phase4_regression_proofs.py` |

---

## 4. Overall Suite Validation Result
- **Test execution:** `python -m pytest`
- **Results:** 93 passed, 1 warning (deprecation warning in third-party library starlette).
- **Exit Code:** 0.
