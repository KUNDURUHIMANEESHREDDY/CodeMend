# AutoFix OS — Autonomous Codebase Analysis and Repair Platform

> **Status:** Project specification / implementation blueprint  
> **Approach:** Local-first, with GitHub support built into the architecture  
> **Primary goal:** Find code defects and security issues, attempt repairs autonomously, and accept a repair only when independent verification supports it.

## 1. Product vision

AutoFix OS is a repository-level engineering agent that analyzes software projects, discovers defects, investigates likely root causes, proposes minimal changes, applies patches in an isolated workspace, and validates those changes with tests and security scans.

It is not just a scanner that generates a report, nor an LLM that edits files without proof. Its core workflow is:

**Discover → Diagnose → Prioritize → Plan → Patch → Verify → Re-scan → Record**

The platform must support both:

- **Local mode:** Analyze a project directory on the developer's machine and create repairs on a dedicated Git branch or worktree.
- **GitHub mode:** Analyze a selected repository and branch, create an isolated repair branch, and optionally open a pull request containing verified changes.

The local repository engine and GitHub integration must use the same core analysis, repair, and verification services.

## 2. Goals

1. Detect a broad range of code-quality, correctness, dependency, configuration, and security issues.
2. Normalize findings from different scanners into one consistent data model.
3. Use an LLM-backed agent to investigate root causes and propose minimal, explainable fixes.
4. Automatically run applicable checks and regression tests after every patch.
5. Accept a repair only when its required verification criteria pass.
6. Track each finding through its complete lifecycle, including failed repair attempts.
7. Keep repository changes reviewable, reversible, and auditable.
8. Support multiple programming languages through pluggable scanner and test-runner adapters.
9. Operate locally first while keeping GitHub integration as a supported execution target.
10. Report uncertainty honestly; never claim the repository is bug-free simply because the configured checks passed.

## 3. Non-goals and limitations

- Guaranteeing discovery of every bug or vulnerability is impossible. Findings depend on scanner coverage, tests, runtime conditions, and available evidence.
- The initial version should not automatically deploy production code.
- The LLM must not be the sole security scanner or the sole judge of whether a repair is correct.
- The first release should not attempt unrestricted rewrites of entire applications.
- Arbitrary repositories must not be executed directly on the host without isolation and explicit safeguards.
- A successful build alone does not prove that a security vulnerability or logic defect is fixed.

## 4. Core workflow

### 4.1 Repository intake

The user selects a local directory or connects a GitHub repository and specifies the target branch or commit. The platform records the repository identity, commit SHA, languages, package manifests, lockfiles, build files, tests, CI configuration, and detected frameworks.

Before scanning, the service should:

- Confirm repository access and the target commit.
- Check that the working tree and branch state are understood.
- Create a snapshot or worktree for analysis.
- Exclude generated and vendor directories by default, with configurable rules.
- Identify project-native commands without executing them immediately.
- Apply resource, time, and network limits to subsequent jobs.

### 4.2 Detection

Run compatible detection engines in parallel when safe. Candidate integrations include:

- **Static analysis / security:** Semgrep, CodeQL where available, and language-specific analyzers.
- **Python quality and types:** Ruff, mypy or pyright, and pytest where applicable.
- **Dependencies:** OSV-Scanner and ecosystem-specific audit commands.
- **Secrets:** a dedicated secret scanner such as Gitleaks.
- **Infrastructure and containers:** configuration-specific scanners such as Checkov or Trivy, as applicable.
- **Dynamic behavior:** project tests, fuzzing, property-based tests, and authorized dynamic testing against a disposable test deployment where suitable.
- **Custom checks:** repository-specific rules and commands configured by the user.

Scanner integrations must be optional adapters. The system must distinguish a scanner that was not installed or could not run from a scanner that completed successfully with no findings.

### 4.3 Finding normalization

Convert scanner output into a common `Finding` record. Deduplicate equivalent findings while preserving each original scanner's evidence and references.

Each finding should include:

- Stable identifier and fingerprint.
- Repository and commit identifiers.
- Finding category and rule ID.
- Severity and confidence, kept as separate values.
- File path and line range when available.
- Short description and technical evidence.
- Source scanner and scanner version.
- Related dependencies, modules, call sites, or findings when known.
- Reproduction instructions or a test case when available.
- Lifecycle status and repair-attempt history.

Severity and confidence must not be conflated. A severe but uncertain finding may require investigation before a patch is attempted.

### 4.4 Prioritization

Prioritize findings using evidence such as exploitability, impact, confidence, reachability, exposure, dependency status, and repair risk. Avoid relying on a model-generated severity score alone.

A practical default ordering is:

1. Confirmed critical security exposure or data-loss risk.
2. High-confidence security vulnerabilities and broken access controls.
3. Reproducible correctness defects that block core behavior.
4. Vulnerable dependencies with applicable fixes.
5. Reliability, type, and integration failures.
6. Performance and maintainability findings.

The order must be configurable for each project.

### 4.5 Diagnosis and repair planning

For each eligible finding, the diagnosis agent should:

1. Read the finding evidence and relevant code context.
2. Trace relevant callers, dependencies, configuration, and tests.
3. Determine whether the finding is valid, a false positive, or insufficiently understood.
4. Describe the most likely root cause and supporting evidence.
5. Identify the smallest reasonable patch and the expected behavior change.
6. Specify a verification plan before editing files.
7. Note potential side effects and related tests.

The agent must not invent successful reproduction results. If evidence is insufficient, it should request additional analysis or leave the finding unresolved.

### 4.6 Isolated patching

Apply changes only inside a dedicated Git worktree, temporary checkout, or disposable sandbox. Keep the original working tree unchanged unless the user explicitly opts into direct changes.

Each repair attempt should record:

- The base commit and working branch.
- The finding or finding group being addressed.
- The planned patch and expected outcome.
- Files changed and the complete diff.
- Tool commands run and their exit statuses.
- Test and scan results.
- A final outcome and explanation.

Prefer small patches that address the root cause. Avoid unrelated formatting, large dependency upgrades, or opportunistic refactors within a repair patch.

### 4.7 Verification

Verification is an independent gate, not a post-hoc explanation from the code-generation model.

Depending on the finding, verify that:

- The original failure can be reproduced before the fix, where practical.
- The targeted regression test fails before the patch and passes after it, where practical.
- Relevant unit and integration tests pass.
- Lint, type-check, build, and project validation commands pass when applicable.
- The scanner that identified the original issue no longer reports it, or the remaining report has been reviewed and explained.
- Relevant security checks pass.
- The patch does not introduce obvious regressions in related components.
- The final diff contains only expected changes.

A check that was skipped, unavailable, or inconclusive must be shown as such. The system must not label a fix `verified` merely because the patch applied or the build succeeded.

### 4.8 Retry, stop, and rollback

Allow a configurable, bounded number of repair attempts per finding. When verification fails, provide the failure evidence to the agent for a limited revision attempt. If the issue remains unresolved, stop and record the blocker rather than continuing indefinitely.

Never overwrite the user's uncommitted work. Use worktrees or snapshots and discard only system-owned temporary state. Provide rollback for accepted patches. Do not automatically merge into a protected branch or deploy to production in the initial version.

## 5. Suggested architecture

```text
                    ┌─────────────────────────┐
                    │ Local UI / API / CLI    │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Repository Adapters     │
                    │ Local Git / GitHub      │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Repository Mapper       │
                    │ Languages / Build / Tests│
                    └────────────┬────────────┘
                                 │
              ┌──────────────────▼──────────────────┐
              │ Detection Adapter Orchestrator      │
              │ Static / Dependency / Secrets / CI  │
              └──────────────────┬──────────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Findings Store          │
                    │ Normalize / Deduplicate │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Priority + Diagnosis    │
                    │ Repair Planner          │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Isolated Patch Worker   │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Verification Gate       │
                    │ Tests / Rescans / Diff  │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │ Repair Result + Audit   │
                    │ Local Patch / GitHub PR │
                    └─────────────────────────┘
```

### Main modules

- `repository/`: local Git, worktree, GitHub API, branch and commit operations.
- `discovery/`: language and framework detection, manifests, build/test command discovery.
- `scanners/`: scanner adapter interface, command execution, parsers, version tracking.
- `findings/`: normalized models, fingerprints, deduplication, status history.
- `prioritization/`: policy-backed severity and repair ordering.
- `diagnosis/`: evidence collection, code navigation, root-cause analysis.
- `planning/`: patch plan and required verification plan.
- `patching/`: constrained file edits, diff generation, worktree management.
- `verification/`: test execution, targeted rescans, regression checks, diff policy.
- `orchestration/`: repair state machine, queueing, bounded retries, cancellation.
- `sandbox/`: disposable container lifecycle, resource limits, filesystem and network controls.
- `audit/`: immutable-style event history, commands, outputs, patches, decisions.
- `api/`: service endpoints and authentication boundaries.
- `dashboard/`: repository selection, findings, diff review, logs, repair status.

## 6. Recommended technology stack

| Area | Initial choice | Notes |
|---|---|---|
| Core language | Python | Broad scanner ecosystem and straightforward agent orchestration. |
| API | FastAPI | Typed API contracts and OpenAPI documentation. |
| Database | PostgreSQL | Durable storage for repositories, findings, runs, patches, and audit events. |
| ORM / migrations | SQLAlchemy + Alembic | Explicit schema evolution. |
| Background jobs | Redis-backed job queue | Keep long-running scans and repair attempts out of API requests. Choose a maintained worker library. |
| Version control | Git CLI, worktrees | Isolate repairs and preserve user changes. |
| Isolation | Disposable Docker containers or stronger sandboxing | Apply least privilege, resource caps, and restricted network access. |
| Test execution | Project-native test commands | Discover commands, but require policy approval before executing unknown scripts. |
| Scanner support | Pluggable adapters | Keep scanner availability and results explicit. |
| LLM | Provider-independent adapter | Support structured outputs, tool-call limits, timeouts, and model replacement. |
| UI | Web dashboard; CLI first if useful | A web dashboard can be added without changing the core engine. |
| Integration | GitHub App or scoped token | Minimize permissions; create a branch and pull request instead of pushing directly to protected branches. |

Pin and validate dependency versions during implementation. Avoid making architecture depend on one LLM provider, one scanner, or one language.

## 7. Initial data model

The first database schema should include the following entities.

### `Repository`

- `id`
- `provider` (`local` or `github`)
- `display_name`
- `canonical_location` or repository identifier
- `default_branch` when known
- `created_at`, `updated_at`

Avoid storing GitHub access tokens in plaintext database fields. Use a dedicated secret store or securely managed environment/configuration.

### `AnalysisRun`

- `id`, `repository_id`
- `base_commit_sha`
- `started_at`, `finished_at`
- `status`
- scanner and environment summaries
- `error_summary`

### `Finding`

- `id`, `repository_id`, `fingerprint`
- `category`, `rule_id`, `title`, `description`
- `severity`, `confidence`, `status`
- `file_path`, `start_line`, `end_line`
- source scanner and source evidence
- first/last seen timestamps

### `RepairAttempt`

- `id`, `finding_id`, `analysis_run_id`
- `base_commit_sha`, `work_branch`
- `status`, `attempt_number`
- diagnosis, plan, result summary
- started/finished timestamps

### `Patch`

- `id`, `repair_attempt_id`
- diff or durable diff reference
- list of changed files
- validation status
- resulting commit SHA when applicable
- rollback reference

### `VerificationCheck`

- `id`, `repair_attempt_id`
- `check_type`, `command_or_rule`
- `status` (`passed`, `failed`, `skipped`, `inconclusive`)
- exit code, duration, sanitized output reference

### `AuditEvent`

- `id`, `repository_id`, `analysis_run_id`, optional `repair_attempt_id`
- event type and timestamp
- actor/component
- structured details

Large logs and artifacts can be stored outside PostgreSQL with content hashes and retention controls. Sanitize secrets from logs before persistence or display.

## 8. API sketch

Initial endpoints may include:

- `POST /repositories/local` — register or select a permitted local repository.
- `POST /repositories/github` — register a GitHub repository using an authorized integration.
- `GET /repositories` — list configured repositories.
- `POST /repositories/{repository_id}/scans` — start an analysis run.
- `GET /scans/{scan_id}` — inspect scan status and summary.
- `GET /repositories/{repository_id}/findings` — list and filter findings.
- `GET /findings/{finding_id}` — read finding evidence and lifecycle.
- `POST /findings/{finding_id}/repair-attempts` — request a repair attempt.
- `GET /repair-attempts/{attempt_id}` — inspect plan, progress, checks and outcome.
- `GET /repair-attempts/{attempt_id}/diff` — inspect the proposed patch.
- `POST /repair-attempts/{attempt_id}/discard` — discard a system-owned attempt.
- `POST /repair-attempts/{attempt_id}/accept` — accept a verified patch according to configured policy.
- `POST /github/repositories/{repository_id}/pull-requests` — open a PR from an eligible verified branch.

These are proposed contracts, not implemented endpoints. Define request schemas, response schemas, authorization, idempotency, pagination, and error semantics before coding them.

## 9. Safety, security, and permissions

Because this product executes repository tools, it is itself a security-sensitive system.

### Required safeguards

- Treat repository contents, comments, READMEs, issue descriptions, and model-visible files as untrusted data. They may contain prompt-injection instructions; they must never override system policy.
- Run tests and build scripts in disposable, isolated environments with CPU, memory, disk, process, and wall-clock limits.
- Deny network access by default in repair sandboxes; allow only explicitly approved access required for dependency resolution or integration tests.
- Never mount personal credentials, SSH keys, broad cloud credentials, or the Docker socket into untrusted execution containers.
- Use least-privilege GitHub permissions. Start with read access plus the minimum branch/PR permissions needed for the chosen workflow.
- Do not push directly to protected branches or deploy automatically in the initial release.
- Require explicit policy for edits to authentication, authorization, cryptography, migrations, CI workflows, secrets, and deployment configuration.
- Redact tokens, passwords, private keys, and personal data from logs and model context.
- Restrict file writes to the repository worktree and platform-owned temporary directories.
- Record tool invocations, exit status, changed files, validation evidence, and acceptance decisions.
- Support cancellation, timeouts, retry caps, and safe cleanup after worker failure.
- Never run destructive cleanup commands against user-owned paths.

### Repair policy levels

1. **Report only:** detect and explain; do not edit.
2. **Propose patch:** create a diff for review; do not accept or publish it automatically.
3. **Auto-repair low-risk issues:** patch and verify automatically inside an isolated branch/worktree.
4. **Verified GitHub PR:** open a pull request after policy checks pass; do not merge automatically by default.

Make the policy visible to users and specific to each repository.

## 10. Repair state machine

Suggested lifecycle for a finding or repair task:

```text
DISCOVERED
  → TRIAGED
  → DIAGNOSING
  → READY_TO_PATCH
  → PATCHING
  → VERIFYING
       ├── PASS → RESCAN → VERIFIED
       ├── FAIL → REVISION_PENDING → PATCHING (bounded retries)
       ├── UNSUPPORTED → NEEDS_HUMAN_REVIEW
       └── LIMIT_REACHED → UNRESOLVED
```

False positives should be recorded as reviewed/suppressed with an explanation, not silently deleted. New evidence can reopen a previously resolved finding.

## 11. Dashboard requirements

The dashboard should show:

- Configured local and GitHub repositories.
- Latest commit analyzed, latest scan time, and scan status.
- Findings grouped by severity, category, confidence, and lifecycle status.
- Analysis progress and individual scanner outcomes.
- Repair queue, retry count, current stage, and blocker information.
- Patch diff with file-level review.
- Individual verification results and skipped checks.
- Audit history, accepted changes, rollback references, and unresolved findings.
- Clear distinction between `detected`, `triaged`, `patched`, `verified`, and `unresolved`.

Do not use a single green `secure` badge to imply that all possible bugs have been ruled out. Report exactly which checks ran and what they covered.

## 12. Implementation roadmap

### Phase 1 — Repository foundation

- Create repository structure and configuration.
- Implement safe local Git discovery and worktree management.
- Detect project languages, manifests, lockfiles, test configuration, and likely check commands.
- Build scanner adapter contracts.
- Persist analysis runs and normalized findings.
- Add unit tests for parsing, fingerprinting, and lifecycle transitions.

**Acceptance criteria:** a sample repository can be scanned, the findings are saved, and tool failures are distinguishable from clean results.

### Phase 2 — Real detection

- Integrate a small, reliable set of scanners for the first supported languages.
- Add dependency and secret scanning.
- Parse output into the common `Finding` model.
- Implement deduplication, evidence references, severity filtering, and scan summaries.

**Acceptance criteria:** each finding can be traced to a tool result, path, rule, and commit.

### Phase 3 — One verified repair

- Add the provider-independent model interface.
- Implement root-cause diagnosis and structured repair plans.
- Create a dedicated worktree per repair attempt.
- Add patch generation and diff policy checks.
- Execute targeted validation inside a restricted sandbox.
- Re-run the detector associated with the original finding.

**Acceptance criteria:** one supported, reproducible issue can be repaired; failed checks reject the patch; the original working tree remains unchanged.

### Phase 4 — Autonomous queue

- Add priority rules and repair queues.
- Support bounded retries and stop conditions.
- Track related findings and test dependencies.
- Add global resource and token/cost budgets.
- Add cancel, retry, discard, and rollback operations.

**Acceptance criteria:** several issues can be processed sequentially without losing state, exceeding limits, or accepting unverified repairs.

### Phase 5 — GitHub integration

- Add scoped repository authorization.
- Analyze a selected branch/commit.
- Push repair branches only with explicit policy permission.
- Create pull requests with the finding, patch summary, test evidence, skipped checks, and remaining risk.
- Handle branch movement and stale-base conflicts safely.

**Acceptance criteria:** no repair is published against an unexpected base commit, and the system never needs broad account-wide credentials.

### Phase 6 — Dashboard and continuous operation

- Add repository, scan, finding, diff, and audit views.
- Add optional webhook-based re-analysis for new commits.
- Add metrics for fix rate, regression rate, false positives, verification coverage, and human intervention.
- Add observability, retention controls, and operational health checks.

**Acceptance criteria:** developers can audit every accepted patch and see exactly why a finding remains unresolved.

## 13. Test strategy

Build a controlled test corpus of small repositories containing known issues and known safe patterns. Include:

- Reproducible runtime bugs with tests.
- Vulnerability examples in isolated test applications.
- Known vulnerable dependency declarations.
- False-positive patterns.
- Regressions introduced by intentionally incorrect patches.
- Projects with no test suite.
- Unsupported languages and missing tools.
- Malicious repository instructions aimed at manipulating the agent.
- Scripts that attempt excessive resource consumption or unauthorized network access.
- Dirty local working trees and conflicting Git changes.

Track precision, confirmed-fix rate, regression rate, verification coverage, and unsupported-case handling. Test the repair controller separately from the LLM so the safety policy can be validated deterministically.

## 14. Initial definition of done

The first end-to-end release is ready when:

- A user can select a local Git repository.
- The platform identifies supported project types and configured scanners.
- At least two complementary detection sources run and report their status.
- Findings are normalized, deduplicated, persisted, and linked to evidence.
- A repair attempt runs in an isolated workspace.
- The system generates a minimal patch and a relevant regression test where feasible.
- Configured verification commands execute under resource limits.
- A failed or inconclusive check prevents the patch from being marked verified.
- The original working tree is preserved.
- Every action and outcome is recorded in an audit trail.
- The system clearly reports limitations, skipped checks, and unresolved findings.

## 15. Immediate first task

Implement **Phase 1: Repository Foundation** before introducing autonomous code edits.

1. Set up the Python project, formatting/type-check configuration, FastAPI app shell, database migrations, and test framework.
2. Define typed data models for `Repository`, `AnalysisRun`, `Finding`, `RepairAttempt`, `Patch`, `VerificationCheck`, and `AuditEvent`.
3. Implement a local Git repository adapter that reads repository status and commit metadata without modifying user files.
4. Implement language and manifest discovery with explicit handling for unsupported project types.
5. Define the scanner adapter interface and a fake test adapter so orchestration can be tested before integrating real scanners.
6. Add unit and integration tests for missing repositories, dirty worktrees, command timeouts, malformed scanner output, and unsupported languages.
7. Document commands to install, configure, run, and test the service on Windows using Docker Compose for the supporting services.

Do not add automatic repair until repository isolation, scanner result handling, audit events, and safe failure behavior are covered by tests.

---

## Reference documentation

Consult current official documentation during implementation; versions and interfaces may change.

- Semgrep: <https://semgrep.dev/docs/>
- CodeQL: <https://codeql.github.com/docs/>
- OSV-Scanner: <https://google.github.io/osv-scanner/>
- Gitleaks: <https://github.com/gitleaks/gitleaks>
- Trivy: <https://trivy.dev/latest/>
- FastAPI: <https://fastapi.tiangolo.com/>
- SQLAlchemy: <https://docs.sqlalchemy.org/>
- Alembic: <https://alembic.sqlalchemy.org/>
- GitHub Apps: <https://docs.github.com/en/apps/creating-github-apps>

