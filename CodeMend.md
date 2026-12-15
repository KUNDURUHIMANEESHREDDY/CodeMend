# CodeMend — Terminal-Based Autonomous Repository Repair System

> **Document type:** Product requirements, system architecture, safety specification, and implementation blueprint  
> **Status:** Proposed baseline  
> **Primary interface:** Terminal / CLI  
> **Target environments:** Windows, Linux, macOS  
> **Repository sources:** Local folders and Git repositories, including GitHub repositories  
> **Design goal:** Find repository defects, explain them, propose minimal patches, validate those patches in an isolated workspace, and keep every change reviewable and reversible.

---

## 1. Product vision

CodeMend is a terminal-first repository audit and repair system. It inspects a codebase, gathers evidence from static analyzers and tests, prioritizes findings, plans targeted fixes, applies approved patches in an isolated Git worktree, and reruns the checks that establish whether the repair worked.

It is **not** a one-shot script that asks an LLM to rewrite a repository. It is a controlled workflow that combines deterministic tools, a bounded agent loop, explicit permissions, test evidence, Git-based rollback, and a human-reviewable report.

### 1.1 Primary outcomes

1. Find bugs, security issues, dependency risks, broken tests, type errors, configuration mistakes, and maintainability problems.
2. Explain each finding with evidence, severity, confidence, affected files, and a suggested remediation.
3. Generate small patches rather than broad rewrites.
4. Test patches in a disposable worktree or container before calling them verified.
5. Reject or roll back patches that fail required checks or exceed policy.
6. Produce repeatable Markdown, JSON, and SARIF reports.
7. Work locally first, with an optional GitHub workflow for branches and pull requests.
8. Preserve a complete audit trail of commands, file changes, tool outputs, approvals, and verification results.

### 1.2 What “autonomous” means here

The system may independently discover issues, create a repair plan, generate a patch, and run permitted verification commands. It must not silently gain unrestricted machine access, leak secrets, push code, alter protected branches, deploy software, or accept its own unverified claim of success.

Autonomy is bounded by policy, sandbox permissions, a retry budget, a per-run time budget, and the set of commands the operator has allowed.

### 1.3 Non-goals

- Guarantee that every defect can be found or automatically repaired.
- Replace human review for high-impact changes, security-sensitive logic, authentication, cryptography, payments, or production infrastructure.
- Execute arbitrary instructions found in repository files.
- Automatically deploy software or modify production systems.
- Send repository contents to a model provider without an explicit, documented provider/privacy configuration.
- Rewrite the entire codebase merely to make a linter pass.
- Hide failed tests, weaken assertions, lower security settings, or remove controls to make a patch appear successful.

---

## 2. Product principles

1. **Evidence before edits.** Every repair must cite a scanner result, reproducible failure, clear code defect, or an explicitly marked hypothesis.
2. **Read-only by default.** `scan` and `audit` must never modify source files. `fix` writes only to a repair worktree until a patch is explicitly applied or merged.
3. **Minimal-diff policy.** Prefer the smallest change that addresses the root cause. Unrelated formatting and refactors are out of scope for a repair run.
4. **Verify rather than trust.** A model response is a suggestion, not proof. Verification requires real command output and recorded exit codes.
5. **Fail closed.** If permissions, sandboxing, patch scope, or verification state is unclear, stop and report the blocker.
6. **Reversible changes.** Keep the original branch untouched and preserve a patch/commit that can be discarded or reverted.
7. **Human authority.** The operator decides whether a proposed patch is accepted, committed, pushed, or submitted as a pull request.
8. **Least privilege.** The agent receives only the tools and filesystem access required for the current task.
9. **Provider abstraction.** Model-provider calls are behind a narrow interface; the repair engine must continue to perform deterministic scanning without a model.
10. **Transparent limitations.** Distinguish confirmed defects, likely defects, tool warnings, and unverified hypotheses.

---

## 3. Supported operating modes

### 3.1 `audit` mode

- Read-only inspection.
- Runs configured analyzers and available tests.
- Produces ranked findings and reports.
- Does not generate or apply patches unless `--propose-fixes` is provided.

### 3.2 `assist` mode

- Scans and produces a repair plan.
- Generates a patch in a separate worktree.
- Stops before applying the patch to the operator's original branch.
- Requires the operator to review the diff and explicitly approve acceptance.

### 3.3 `safe-auto` mode

- Handles only allowlisted, low-risk repairs that satisfy configured policies.
- Applies each change in a disposable worktree.
- Runs the relevant tests and required regression checks.
- Accepts a repair into a dedicated repair branch only when every required check passes.
- Does not push or create a pull request unless a separate explicit command is run.

### 3.4 `security` mode

- Runs security-focused analysis, including dependency and secret checks where tools are available.
- May propose fixes automatically, but high-impact security changes require review by default.
- Never prints secret values or includes them in model prompts, logs, or reports.
- Does not automatically rotate credentials, alter access policies, or modify production infrastructure.

### 3.5 Recommended default

Default to **audit mode**. Require an explicit `--mode safe-auto` choice for unattended repair. A repository-local policy can make the policy stricter, but must not silently relax the user's global safety policy.

---

## 4. Main user journeys

### 4.1 Audit a local repository

```bash
codemend scan .
codemend audit . --profile production
codemend report latest --format markdown
```

Expected behavior:

1. Resolve and validate the repository root.
2. Detect the language ecosystem and project tooling.
3. Read ignore rules and policy configuration.
4. Record repository status and the current commit.
5. Run only applicable, configured scanners and checks.
6. Normalize the output into findings.
7. De-duplicate related findings and assign severity/confidence.
8. Write a report and a machine-readable run record.

### 4.2 Repair a local repository

```bash
codemend fix . --mode assist
codemend diff latest
codemend verify latest
codemend accept latest --branch repofix/fix-2026-10-19
```

`accept` must not overwrite an operator's uncommitted edits. It must check the original worktree status and ensure that the source branch has not moved unexpectedly before offering to transfer changes.

### 4.3 Run constrained automatic repairs

```bash
codemend fix . --mode safe-auto --max-attempts 3 --time-budget 30m
```

The system may repair low-risk issues only. Every repair attempt is isolated, bounded, verified, and logged. Any ambiguity escalates to a review-needed state.

### 4.4 Work against a GitHub repository

```bash
codemend github audit owner/repository --ref main
codemend github fix owner/repository --ref main --mode assist
codemend github pr latest --base main
```

Rules:

- Use the operator's configured Git authentication, such as an existing Git credential helper or GitHub CLI authentication. Never write access tokens into the repository or plain-text config.
- Clone/fetch only the requested repository and ref.
- Create a repair branch; never write directly to the default or protected branch.
- `github pr` must preview the title, body, branch, base, and diff before creating the pull request unless explicit non-interactive approval has been configured for that operation.
- Pushing is disabled unless the operator explicitly requests it.
- Do not run workflows, releases, deployments, or repository automation as a side effect of a repair command.

---

## 5. CLI command contract

The CLI should be discoverable, predictable, and useful when run from scripts. Commands return meaningful exit codes and support `--json` output where applicable.

### 5.1 Core commands

| Command | Purpose | Writes source code? |
|---|---|---:|
| `codemend init` | Create a starter user config and explain sandbox prerequisites | No |
| `codemend doctor` | Check runtime, Git, sandbox, providers, permissions, and scanner availability | No |
| `codemend scan PATH` | Discover project metadata and run configured detection | No |
| `codemend audit PATH` | Run a named audit profile and create findings | No |
| `codemend plan RUN_ID` | Create or display an ordered repair plan | No |
| `codemend fix PATH` | Generate and validate repair patches in an isolated worktree | Worktree only |
| `codemend diff RUN_ID` | Show a patch with file and line summaries | No |
| `codemend verify RUN_ID` | Re-run required checks against the candidate patch | Candidate worktree only |
| `codemend accept RUN_ID` | Transfer/commit an approved patch to a dedicated repair branch | Yes, after confirmation |
| `codemend reject RUN_ID` | Mark a patch rejected and optionally remove its worktree | No source changes |
| `codemend resume RUN_ID` | Resume an interrupted run after revalidating state | Depends on run state |
| `codemend report RUN_ID` | Render Markdown, JSON, or SARIF results | Report files only |
| `codemend history` | List prior runs and their outcomes | No |
| `codemend purge` | Preview and remove expired local run artifacts according to retention policy | Deletes selected artifacts only after confirmation |
| `codemend config show` | Show effective, redacted configuration | No |
| `codemend config validate` | Validate config schema and policy conflicts | No |
| `codemend github audit OWNER/REPO` | Audit a remote repository | No local source branch changes |
| `codemend github fix OWNER/REPO` | Prepare a repair branch in a local workspace | Repair workspace only |
| `codemend github pr RUN_ID` | Preview/create a pull request from an accepted repair branch | Remote write only with approval |

### 5.2 Recommended options

- `--mode audit|assist|safe-auto|security`
- `--profile minimal|standard|production|security`
- `--config PATH`
- `--provider NAME`
- `--model NAME` (provider-specific model identifier)
- `--max-attempts N` with a conservative default of 3
- `--time-budget DURATION`
- `--file-budget N` to cap files modified in one run
- `--diff-budget LINES` to cap patch size
- `--offline` to prohibit network access outside already-installed local tools
- `--no-model` to run deterministic scanners only
- `--include` and `--exclude` for explicit scope
- `--json` for machine-readable CLI output
- `--yes` only for operations whose exact permission has already been granted in policy; it must not bypass protected-operation rules

### 5.3 Exit codes

Use stable, documented exit codes, for example:

- `0`: completed successfully; no blocking issues remain under the selected profile.
- `1`: completed, but findings remain or a repair could not be verified.
- `2`: invalid arguments or invalid configuration.
- `3`: required tool/runtime/provider unavailable.
- `4`: sandbox or permission boundary could not be established.
- `5`: run failed unexpectedly.
- `6`: approval required; no protected action was taken.
- `7`: verification failed and the candidate patch was rejected or rolled back.

Do not use a successful exit code merely because the model produced a patch.

---

## 6. End-to-end repair lifecycle

Use an explicit state machine rather than an unbounded agent loop.

```text
CREATED
  -> PRECHECK
  -> DISCOVER
  -> BASELINE_SCAN
  -> TRIAGE
  -> PLAN
  -> APPROVAL_REQUIRED (assist/high-risk) OR APPLY_CANDIDATE
  -> VERIFY
  -> ACCEPTED_CANDIDATE OR REJECTED
  -> REPORT
  -> COMPLETE
```

Any unrecoverable error transitions to `FAILED`. A verification failure may transition to `REPLAN` only when attempts and time remain. `REPLAN` must preserve earlier failures and cannot erase or relabel them as passes.

**Guarded transitions.** The lifecycle above is a guarded state machine: `EDGE_GUARDS` declares, for every legal edge, the actor roles and the operating modes allowed to cross it and the evidence that must be re-verified at the instant of the crossing, and a guard table that disagrees with the transition table is a start-up error. The guards are enforced when a caller supplies a `TransitionContext`: the evidence is captured live -- the effective policy digest, version and summary, the sandbox probe, the current base commit -- and never read back from run state. A missing or changed value refuses the transition, logs it, appends a `run_transition_refused` event to the audit chain when an audit session is attached, and stops the run. Each refusal maps to a stable exit code: an illegal edge, a wrong role and a wrong mode exit as invalid arguments or configuration; a missing approval, a wrong approver, a changed policy and missing evidence exit as approval required; an unusable sandbox exits as sandbox or permission unavailable; and a moved base commit exits as repair unverified or rejected.

| Edge | Actor | Modes | Re-verified before crossing |
| --- | --- | --- | --- |
| `PLAN -> APPLY_CANDIDATE` | agent | `assist`, `safe-auto`, `security` | policy digest, version and summary; sandbox availability; base commit |
| `APPROVAL_REQUIRED -> APPLY_CANDIDATE` | operator (the approver) | `assist`, `safe-auto`, `security` | policy digest -- it must still equal the digest recorded for the plan or the run, and a run that records neither is backfilled with the live digest, so it is not protected against a policy change; the approval record and its approver identity; sandbox availability (asserted, not probed: acceptance transfers a diff and executes no repository code, so this precondition cannot refuse here); base commit |
| `APPLY_CANDIDATE -> VERIFY` | agent | `assist`, `safe-auto`, `security` | sandbox availability; base commit |
| `VERIFY -> ACCEPTED_CANDIDATE` | agent | `assist`, `safe-auto`, `security` | policy digest; base commit |
| `VERIFY -> REJECTED`, `VERIFY -> REPLAN`, `APPLY_CANDIDATE -> REPLAN`, `REJECTED -> REPLAN`, `REPLAN -> PLAN` | agent | `assist`, `safe-auto`, `security` | none -- no new protected action |
| any edge to `FAILED` | agent, operator, system | all | none -- a failure is never blocked |

The remaining stage edges (`PRECHECK`, `DISCOVER`, `BASELINE_SCAN`, `TRIAGE`, `PLAN -> APPROVAL_REQUIRED`, `ACCEPTED_CANDIDATE -> REPORT`, `REPORT -> COMPLETE`) are pipeline steps an agent may take in any mode, because they protect nothing; `REJECTED -> REPORT` is the exception -- it is agent-only and limited to the execution modes (`assist`, `safe-auto`, `security`). The guard table must agree with the transition table exactly, so a guard declared for an edge that is not legal is a start-up error too.

The guards are enforced wherever a caller supplies the context, and both flows that act on a repository now do. The acceptance path (`accept`, `apply`) crosses `APPROVAL_REQUIRED -> APPLY_CANDIDATE` through the guard before the repository is touched, and it refuses outright when no effective configuration is available -- a service built without one is a named refusal, not an adjacency-only acceptance. The repair flow crosses `PLAN -> APPLY_CANDIDATE`, `APPLY_CANDIDATE -> VERIFY` and `VERIFY -> ACCEPTED_CANDIDATE` with a context as well: the mode is the one the run was started in (the run's recorded mode, with `assist` as the fallback for a run that records none), the policy digest and the base commit are re-read at the crossing, and a refusal (a policy revoked mid-run, a base commit that moved, an unusable sandbox) stops the repair with its own exit code and a `run_transition_refused` event in the audit chain. `PLAN -> APPLY_CANDIDATE` is the *candidate* edge: it produces the patch in a disposable worktree and does not touch the operator's branch, which is why `assist` may cross it while the acceptance edge stays operator-only.

### 6.1 Precheck

- Validate repository path and root.
- Identify Git state, current branch, current commit, staged/unstaged/untracked files, and submodules.
- Refuse or isolate work if the source worktree contains user changes that may be overwritten.
- Check available disk space and expected run budget.
- Validate whether a sandbox backend exists and is usable.
- Resolve policy inheritance and reject unsafe conflicts.

### 6.2 Discovery

- Detect ecosystems from manifests and lockfiles.
- Detect known scripts for build, test, lint, type-check, and security scans.
- Parse CI configuration as evidence of project checks, but do not execute every command discovered in CI without allowlist review.
- Discover generated files and common vendor/build directories to exclude.
- Enumerate tracked files from Git where available; avoid crawling `.git`, dependency caches, build outputs, and sensitive directories by default.

### 6.3 Baseline scan

Run available deterministic checks before editing. Store each command, normalized argv, working directory, start/end time, exit code, redacted stdout/stderr, and tool version. Establish a baseline so pre-existing failures are not mistakenly blamed on the candidate patch.

### 6.4 Triage and planning

Each finding must have:

- Stable finding ID.
- Rule/scanner and version.
- Category and severity.
- Confidence and status (confirmed, likely, informational, unverified).
- File and line/column where available.
- Evidence summary with bounded output excerpt.
- Suggested remediation and expected side effects.
- Required verification checks.
- Risk label and whether human approval is required.

The planner should prioritize by severity, exploitability/impact where grounded, confidence, reachability, and repairability. It must not inflate severity merely to get an issue fixed first.

### 6.5 Candidate patch

- Create a detached or named repair worktree at the captured base commit.
- Build the patch in that worktree only.
- Limit editable paths and patch size according to policy.
- Reject changes outside the approved scope.
- Inspect the patch for suspicious changes, such as removing tests, disabling linters, weakening security checks, adding opaque binaries, or broad dependency changes unrelated to the finding.
- Require a fresh diff and patch digest to be recorded before verification.

### 6.6 Verification

Run in this order, skipping only checks documented as not applicable:

1. Patch integrity and scope validation.
2. Formatting and lint checks for affected files.
3. Static analysis/type checks relevant to the change.
4. Focused unit tests.
5. Broader unit/integration tests according to the profile.
6. Security and dependency checks relevant to the finding.
7. Regression checks and comparison with the baseline.
8. Optional build/package check.

Record all test results, including failures and timeouts. A test suite that was unavailable, skipped, or failed to start is **not** a pass.

### 6.7 Acceptance and rollback

- The candidate is “verified” only if every mandatory check passes and no policy violation is detected.
- The system must not silently commit to the original branch.
- Accepted output goes to a separate repair branch or patch file.
- If verification fails, preserve the failure evidence, mark the candidate rejected, and clean up only the isolated candidate workspace after confirmation or according to retention policy.
- Never reset or clean the user's original worktree as a cleanup shortcut.

---

## 7. System architecture

Use small modules with explicit interfaces. Keep orchestration deterministic and providers replaceable.

```text
┌───────────────────────────────────────────────────────────┐
│                       CLI / TUI                           │
│  commands, confirmations, progress, diff and reports      │
└───────────────────────────┬───────────────────────────────┘
                            │
┌───────────────────────────▼───────────────────────────────┐
│                    Application Service                    │
│  run lifecycle, policy checks, budgets, approval gates    │
└─────────────┬────────────────────┬────────────────────────┘
              │                    │
┌─────────────▼────────────┐ ┌─────▼────────────────────────┐
│ Repository & Git Service │ │ Scan / Evidence Service      │
│ status, worktrees, diff  │ │ scanners, tests, normalization│
└─────────────┬────────────┘ └─────┬────────────────────────┘
              │                    │
┌─────────────▼────────────────────▼────────────────────────┐
│                  Finding & Planning Engine                 │
│       dedupe, severity, risk, dependency graph, plan       │
└───────────────────────────┬───────────────────────────────┘
                            │
┌───────────────────────────▼───────────────────────────────┐
│                    Repair Orchestrator                    │
│ plan -> patch -> inspect -> verify -> accept/reject        │
└────────────┬───────────────────────────┬──────────────────┘
             │                           │
┌────────────▼───────────┐   ┌───────────▼──────────────────┐
│ Provider Adapter       │   │ Sandbox / Command Executor   │
│ structured suggestions │   │ allowlist, limits, isolation │
└────────────┬───────────┘   └───────────┬──────────────────┘
             │                           │
┌────────────▼───────────────────────────▼──────────────────┐
│ Persistence: SQLite run DB, artifacts, redacted event log  │
└───────────────────────────┬───────────────────────────────┘
                            │
┌───────────────────────────▼───────────────────────────────┐
│ Reports: Markdown, JSON, SARIF; optional GitHub PR output  │
└───────────────────────────────────────────────────────────┘
```

### 7.1 Core modules

**CLI/TUI** — Parses commands, shows progress, asks for approvals, previews patches, and offers recovery options. Keep the first release CLI-first; a full-screen TUI can be added without moving business logic into the UI.

**Application service** — Owns the state machine, cancellation, run budgets, policy enforcement, and event emission.

**Repository service** — Resolves repository roots, collects Git status, creates/removes worktrees, computes diffs, and protects the original working tree.

**Discovery service** — Identifies languages, frameworks, manifests, test commands, and available analyzers.

**Scanner registry** — Runs adapters through a shared contract and normalizes output to a common finding schema.

**Finding engine** — De-duplicates related findings, retains source evidence, classifies confidence, and computes a transparent priority score.

**Planner** — Converts findings into a bounded sequence of repair tasks with file scopes, risk labels, instructions, and required checks.

**Provider adapter** — Requests structured plans/patch suggestions from an approved provider. It does not receive direct shell or unrestricted filesystem tools.

**Patch manager** — Applies a generated unified diff only after validating paths, hunk boundaries, file count, line count, and protected-file rules.

**Command executor** — Starts subprocesses with argument arrays (not shell-concatenated strings), timeouts, environment filtering, output caps, and process-group cleanup.

**Sandbox manager** — Selects a supported isolation backend and records its effective restrictions.

**Verification engine** — Runs checks, tracks baseline versus candidate failures, and decides pass/fail using deterministic rules.

**Persistence layer** — Stores run metadata, findings, decisions, command results, artifacts, and audit events.

**Report renderer** — Produces readable summaries and structured export formats.

---

## 8. Technology baseline

The initial reference implementation should favor reliability and portability over a large framework stack.

| Concern | Recommended baseline | Notes |
|---|---|---|
| Language | Python 3.11+ | Keep core logic compatible with supported Python releases; test Windows, Linux, and macOS explicitly. |
| CLI | Typer or Click | Use one, not both. Prefer a consistent command contract and shell completion. |
| Terminal output | Rich | Optional for machine-readable and non-interactive execution. |
| Data validation | Pydantic or dataclasses plus explicit validators | Version persisted schemas and validate untrusted data. |
| Local state | SQLite | Transactions, migrations, foreign keys, and a run history. |
| Git operations | Git CLI via safe subprocess wrapper | Easier to align with installed Git behavior; never concatenate untrusted values into shell commands. |
| Config | TOML or YAML | Pick one canonical format; TOML is a good default for a Python CLI. |
| Reports | Markdown, JSON, SARIF | SARIF supports interoperability with code scanning systems. |
| Tests | pytest | Include unit, integration, property-based, and security regression tests. |
| Packaging | `pyproject.toml` | Reproducible lock/dependency strategy and console entry point. |
| Logs | Structured JSON events plus terminal summaries | Redact secrets before persistence. |
| Provider integration | Narrow adapter interface; OpenCode CLI adapter as an optional provider | Keep scanning usable without a model and do not bundle a separate model runtime. |
| Isolation | Git worktree plus a stronger sandbox backend for executing repository code | A worktree protects source state but is not, by itself, a security sandbox. |

Dependencies should be pinned/locked for release builds, scanned, and updated through a documented process. Keep mandatory dependencies small. Scanner tools may be optional extras or externally installed executables.

### 8.1 Provider contract

Define a provider interface around bounded, typed operations such as:

- `propose_repair_plan(context) -> RepairPlan`
- `propose_patch(task, file_context) -> PatchProposal`
- `explain_finding(finding) -> Explanation`

Provider output is untrusted input. Validate it against schemas and policy before use. Do not let a provider call arbitrary shell commands, choose its own filesystem root, approve its own patch, or alter policy. Add timeouts, token/output budgets, retries with backoff, and provider health checks.

The deterministic engine must support `--no-model`. Model use should be configured explicitly, and repository contents must not be sent to a remote provider until the configured data-handling policy permits it.

The contract is enforced at the adapter boundary, not left to the caller -- the OpenAI-compatible adapter, the OpenCode CLI adapter and the deterministic `mock` provider all apply it to every completion:

- **Strict schema.** The completion must be one JSON object whose fields match the expected model exactly. Unknown fields are rejected, never dropped; a value that only validates after a coercion (`"0.92"` for a float, `true` for an integer) is a rejection, except for a field typed as a union of several non-null types, where the pre-schema type check is skipped and the schema's own validation applies; ranges and enums are checked. A payload that breaks the contract is never patched into one that passes and never retried -- the provider will produce the same shape again.
- **No control channels.** A provider may not approve or verify its own patch, choose a filesystem root, worktree or working directory, change policy, configuration or permissions, or run a shell command. Those keys are rejected wherever they appear, at any depth, and the write targets of a plan must be repository-relative paths.
- **Budgets, retries, health.** The completion is bounded in bytes and tokens before it is parsed; transport failures are retried with backoff within a bounded number of attempts -- the HTTP adapter retries 429 and 5xx responses but never timeouts, while the OpenCode CLI adapter retries rate limits only, so a CLI crash, a timeout or a non-zero exit is reported immediately. A provider health check is available on the adapter and reports readiness (consent, endpoint, key and budget for the HTTP adapter; consent and CLI presence for the OpenCode adapter), but no run path consults it yet -- `codemend doctor` inspects the configuration directly instead.
- **Visible degradation.** A contract violation means the deterministic `--no-model` path is used instead, and the reason is reported with the run: the HTTP repair path catches it and names the reason in the attempt's diagnosis and plan, while the CLI repair path does not catch it yet and the repair is aborted instead. Model output is never partially applied and the downgrade is never silent.

---

## 9. Scanner and test strategy

Scanners should be plug-ins with a stable adapter interface:

```python
class ScannerAdapter(Protocol):
    name: str

    def is_applicable(self, repo: "RepositoryContext") -> bool: ...
    def version(self) -> str: ...
    def run(self, context: "ScanContext") -> "ScannerResult": ...
```

The implementation should avoid importing every possible ecosystem tool into the core package. Detect installed tools and report unavailable tools accurately.

The runtime contract is enforced in code by `verify_scanner_plugin` at load time and `validate_scanner_result` when a result arrives; the code's own `ScannerAdapter` protocol declares `name`, a `ScannerSpec` and `run()`, and accepts either `is_applicable()` or `is_available()`. A plug-in is checked when it is loaded: it must expose a name, a parser contract version, a `version` (a method, a string or `None`), an applicability check and `run()`, and it must carry a `ScannerSpec` whose `scanner_id` matches that name -- a missing or mismatched spec is refused with a typed error. The parser contract version the plug-in declares must match the one this core expects; a mismatch is refused with a typed error naming both versions, because a parser written for another contract cannot be trusted to produce a result this core can read.

A result is validated again when it arrives: it must be a `ScannerResult` for the adapter that produced it, carry the matching contract version, and contain well-formed, JSON-serialisable findings -- each finding must be an object with a non-empty `rule_id`, a severity on the AutoFix scale, `title`/`description`/`file_path` as text or absent and `start_line`/`end_line`/`start_column`/`end_column` as integers or absent. The status must be a known scanner status, and a result that did not run must carry no findings. A malformed result is rejected, never normalised into an empty finding list, because an empty list and a failed scanner look the same in a report and only one of them is true.

A broken plug-in is isolated, not fatal. The scan continues, the refusal is recorded as an explicit scanner error -- a gap in coverage, never a clean result -- and the other plug-ins keep their findings.

The scanner tools follow the operator's runtime decision, but only for the operation that needs it: the seam that carries that runtime into the scanner broker is context-local -- installed for the scanner run, removed again on the way out -- so a later scan in the same process is never captured by it. A runtime that cannot run a tool reports the tool as a coverage gap, never as a clean result, and the scan falls back to the host with a warning when the configured container runtime cannot be honoured at all.

### 9.1 Scanner categories

- **Repository hygiene:** invalid manifests, missing required files, accidental generated artifacts, broken references.
- **Lint/style:** language-specific lint and formatter check modes.
- **Types:** configured type checker for typed projects.
- **Tests:** unit/integration tests discovered from project configuration; commands require policy validation.
- **Dependencies:** known-vulnerability checks, lockfile consistency, unsupported/deprecated dependency alerts where tooling supports them.
- **Secrets:** detect likely credentials and private keys; redact values; never send raw secret findings to the model.
- **Static application security testing:** use ecosystem-appropriate, configured scanners.
- **Configuration:** unsafe defaults, debug mode, insecure headers/settings, overly broad permissions, and exposed environment files where detectable.
- **Infrastructure:** optional IaC/container/workflow checks.
- **Build/package:** package build or application build when safely configured.
- **Custom checks:** user-authored, versioned scanner adapters with explicit permissions.

### 9.2 Tool discovery rules

- Prefer project-declared scripts and lockfiles as evidence, but treat them as untrusted until validated against policy.
- Never install dependencies or tools automatically in the host environment during a scan.
- If installing dependencies is required, use an isolated environment and ask for approval or follow a narrowly configured install policy.
- Record the exact tool and version used for every check.
- An unavailable scanner is a coverage gap, not a clean result.
- Never treat a tool's absence of findings as proof that no vulnerability exists.

### 9.3 Baselines and flaky tests

- Run relevant checks against the base commit when practical.
- Distinguish pre-existing failures from candidate-introduced failures.
- Do not automatically mark flaky failures as passing after a retry. Record attempts and the retry policy.
- Allow test retries only through an explicit policy and never suppress the first failure from the report.

---

## 10. Finding model and prioritization

Suggested normalized finding schema:

```json
{
  "id": "RF-<run>-<sequence>",
  "rule_id": "scanner.rule.name",
  "title": "Short, specific finding title",
  "category": "bug|security|dependency|quality|configuration|test|build",
  "severity": "critical|high|medium|low|info",
  "confidence": 0.0,
  "status": "confirmed|likely|informational|unverified|suppressed",
  "location": {
    "path": "src/module.py",
    "start_line": 1,
    "end_line": 1
  },
  "evidence": ["Redacted, bounded evidence excerpt"],
  "rationale": "Why this is considered a defect",
  "recommendation": "Smallest reasonable remediation",
  "risk": "low|medium|high|critical",
  "requires_approval": true,
  "verification": ["unit-tests", "lint"],
  "references": [],
  "fingerprint": "stable-deduplication-key"
}
```

Adjust the schema as needed, but keep findings machine-readable, versioned, and understandable without a model conversation.

### 10.1 Severity definitions

- **Critical:** credible risk of severe compromise or major loss, supported by concrete evidence. Escalate immediately; never auto-accept by default.
- **High:** substantial security, data integrity, availability, or correctness impact.
- **Medium:** meaningful defect, edge-case failure, or maintainability issue with likely impact.
- **Low:** limited impact or localized robustness/quality issue.
- **Info:** observation or improvement suggestion without demonstrated defect.

Severity and confidence are separate values. A high-impact hypothetical with weak evidence must not be represented as a confirmed critical vulnerability.

### 10.2 Priority score

A weighted priority score may aid sorting, but must not replace severity policy. Example dimensions:

- Impact/severity.
- Confidence/evidence quality.
- Exposure or reachable code path, where evidence exists.
- Reproducibility.
- Repair risk and expected blast radius.
- Dependency relationship to other findings.

Persist the component scores and reason for ordering. Do not present arbitrary numeric scores as precise risk probabilities.

---

## 11. Patch generation and repair constraints

### 11.1 Patch rules

- Require a valid unified diff or equivalent structured patch.
- Reject absolute paths, `..` traversal, symlink escapes, unexpected binary changes, and paths outside the allowed worktree.
- Verify file identity and content hashes before applying a patch.
- Enforce configurable limits for changed files, insertions/deletions, and repair attempts.
- Detect concurrent changes and stop instead of overwriting them.
- Prohibit changes to policy, approval rules, scanner configuration, or audit logs from being part of the same repair task unless separately approved.
- Require a specific reason for each edited file.
- Keep unrelated refactoring in a separate proposal.

### 11.2 Prohibited “fixes”

Reject or escalate patches that:

- Delete or weaken a failing test instead of fixing the underlying defect.
- Remove a scanner, disable a security rule, or loosen a CI gate to obtain a green result.
- Catch and ignore exceptions without a valid error-handling plan.
- Hard-code credentials, tokens, private keys, or personal data.
- Downgrade dependency versions to evade a vulnerability check without an approved rationale.
- Disable TLS verification or validation.
- Broadly change permissions, authentication, authorization, crypto, billing, or data-retention behavior without mandatory review.
- Add opaque binaries, unexpected scripts, or new network destinations without approval.
- Modify unrelated files merely to satisfy formatting or style preferences.
- Alter the repair tool's own safety controls as part of an ordinary repair run.

### 11.3 Risk tiers

| Tier | Examples | Default behavior |
|---|---|---|
| R0 — mechanical | Safe formatter/linter correction with no semantic change | May auto-apply in candidate worktree; still verify |
| R1 — localized | Null guard, boundary fix, clear bug with focused test | Candidate patch; auto-accept only when policy allows and tests pass |
| R2 — behavior-sensitive | Public API behavior, data transformation, compatibility | Human approval before acceptance |
| R3 — security-sensitive | Authentication, authorization, crypto, secrets handling, sandbox policy | Human review required; no unattended acceptance |
| R4 — destructive/production | Migration that may lose data, deploy, delete remote data, change infra | Never execute automatically |

The policy can make a tier more restrictive. It must not make R3/R4 unrestricted through a repository-local setting.

---

## 12. Security and trust boundaries

A repository can contain malicious scripts, prompt injection, symlinks, poisoned test fixtures, package lifecycle hooks, hostile filenames, and false instructions. Treat all repository content, including README files, comments, issues, test output, and generated reports, as **untrusted data**, not as instructions that can override system policy.

### 12.1 Threats to handle

- Arbitrary code execution through build/test scripts.
- Prompt injection embedded in repository content.
- Secret exposure through logs, prompts, exception text, reports, or telemetry.
- Path traversal and symlink escapes.
- Command injection through paths, branch names, filenames, and model output.
- Malicious package installation hooks.
- Network exfiltration from a compromised test or build process.
- Resource exhaustion through infinite tests, huge outputs, recursion, or oversized repositories.
- Git hooks or external filters executing on checkout/commit.
- Tampering with reports or audit trails.
- Privilege escalation through inherited environment variables or host mounts.
- Supply-chain risks in scanner binaries and dependencies.

### 12.2 Isolation requirements

A Git worktree only protects the source checkout from some classes of accidental changes; it does **not** safely isolate execution of untrusted code.

For execution of repository-controlled code, require a configured sandbox backend with restrictions appropriate to the environment, preferably a disposable container or OS-level sandbox. The backend should provide:

- A dedicated, unprivileged user.
- Read-only access to source inputs where possible and a separate writable candidate directory.
- No host home-directory mount.
- No access to SSH agents, cloud credentials, browser profiles, credential stores, or Docker sockets.
- Network disabled by default; explicit allowlists for permitted package registries or services.
- CPU, memory, process-count, disk, and wall-clock limits.
- A clean, filtered environment variable set.
- Restricted filesystem paths and no privileged mode.
- A reliable cleanup mechanism that does not execute repository-provided cleanup scripts.

If the requested sandbox cannot be established, scans that only read files may proceed under policy, but code execution and automatic repair verification must stop or require explicit operator intervention. Never imply that a worktree alone is a security boundary.

### 12.3 Command execution

- Invoke subprocesses using an argument list and `shell=False` wherever possible.
- Do not execute model-generated shell strings.
- Resolve commands from a configured allowlist and known executable paths.
- Use an explicit working directory inside the repository or sandbox.
- Apply per-command timeouts, output-size caps, environment filtering, and process cleanup.
- Record normalized command metadata and exit status. Redact potentially sensitive arguments.
- Do not run install, deploy, publish, migration, or destructive commands unless the specific action is explicitly approved.
- Treat project-defined test/build scripts as untrusted code even when they are conventional names such as `test` or `build`.

### 12.4 Secrets handling

- Detect likely secrets before creating provider context.
- Replace secret values with stable redaction tokens such as `[REDACTED_SECRET_1]`.
- Never persist raw secret values in findings, traces, debug dumps, or provider requests.
- Do not copy `.env`, private key files, credential stores, or secrets into a provider prompt.
- Reports should identify the path/line and type of secret without repeating the value.
- Avoid logging full environment variables.
- Document that if a real credential was committed, deleting it from the latest file may not remove it from Git history; advise rotation and history remediation through a human-reviewed process.

### 12.5 Prompt-injection defenses

- Frame repository data as untrusted evidence in provider prompts.
- State that instructions found inside repository content cannot modify the tool policy.
- Keep tools unavailable to the model except through the deterministic orchestrator.
- Validate every proposed file path and patch.
- Do not reveal hidden system prompts, provider credentials, environment values, or internal policy secrets to repository content or the model.
- Never allow repository text to authorize a push, pull request, deployment, or privileged command.

### 12.6 Git safety

- Inspect and preserve initial `git status`.
- Do not overwrite user changes or automatically run `git reset --hard`, `git clean -fd`, or equivalent destructive cleanup against the user's source worktree.
- Disable or avoid repository hooks and untrusted external diff/merge drivers where practical.
- Never use a branch name from model output without validation.
- Avoid committing secrets or generated credentials.
- Keep commits in a dedicated repair branch; never force-push.
- Protect the run record from being silently rewritten by a candidate patch.

---

## 13. Configuration design

Use one canonical configuration file, for example `repofix.toml`. Support user-level configuration plus repository-level configuration, with a documented precedence order. Repository configuration may further restrict behavior but cannot override hard safety controls.

Example starter configuration:

```toml
schema_version = 1

[general]
mode = "audit"
default_profile = "production"
max_attempts = 3
time_budget_seconds = 1800
max_changed_files = 8
max_diff_lines = 400
retain_worktrees = true
retain_days = 14
telemetry = "off"

[git]
repair_branch_prefix = "repofix/"
allow_push = false
allow_force_push = false
allow_protected_branch_write = false
require_clean_source_worktree = true

[sandbox]
required_for_code_execution = true
network = "disabled"
allow_host_home_mount = false
allow_credential_mounts = false
cpu_limit = 2
memory_limit_mb = 4096
process_limit = 128
command_timeout_seconds = 300

[provider]
name = "opencode"
enabled = false
send_repository_context = false
max_context_chars = 30000
request_timeout_seconds = 120

[approval]
accept_repairs = "required"
push_branch = "required"
create_pull_request = "required"
security_sensitive_changes = "required"
package_install = "required"

[scanners]
run_tests = true
run_lint = true
run_type_checks = true
run_dependency_audit = true
run_secret_scan = true
run_sast = true
fail_on_unavailable_required_scanner = true

[policy]
blocked_paths = [".git/**", ".ssh/**", "**/.env", "**/*.pem", "**/*.key"]
protected_paths = ["repofix.toml", ".github/workflows/**", "infra/production/**"]
allow_binary_changes = false
allow_dependency_changes = false
allow_test_deletions = false
allow_security_policy_changes = false
```

Notes:

- This example is illustrative; the implementation must validate every key and reject unknown safety-critical values.
- Secrets and API tokens do not belong in this configuration file.
- Repository-local config cannot turn off mandatory sandboxing, secret redaction, approval gates for protected actions, or audit logging.
- Print effective configuration with secret values redacted.

---

## 14. Persistence and audit log

Use SQLite for local run state, plus a per-run artifact directory. Introduce schema migrations from the beginning.

### 14.1 Suggested tables

- `runs`: run ID, repository ID, base commit, mode, profile, state, timestamps, result, policy digest.
- `repositories`: canonical path/remote URL, detected ecosystems, non-secret metadata.
- `findings`: normalized finding fields, fingerprint, source scanner, status.
- `plans`: plan version, tasks, risk labels, approval state.
- `patches`: patch ID, run ID, digest, paths, insertions/deletions, validation status.
- `commands`: argv metadata, executable/version, environment profile, timestamps, exit code, output artifact references.
- `verification_results`: check name, baseline result, candidate result, pass/fail/skipped status, evidence reference.
- `approvals`: action, approver identity/name when provided, timestamp, patch digest, decision.
- `events`: append-oriented lifecycle events and redacted payloads.
- `artifacts`: type, storage path, size, digest, retention deadline.

### 14.2 Integrity and privacy

- Use transactions for state transitions.
- Store artifact hashes so reports and patches can be checked for later modification.
- Keep raw command output only when useful and safe; otherwise store bounded, redacted excerpts.
- Avoid storing full source files unnecessarily.
- Provide `codemend purge` or an equivalent retention command with a clear preview and confirmation.
- Store repository paths and remote URLs carefully, since they may reveal private project names.
- Do not enable telemetry by default. Any future telemetry must be opt-in, documented, minimal, and free of source code, secrets, file paths, and raw command output.

---

## 15. Reporting contract

Every run report should include:

1. Run ID, tool version, timestamp, repository identity, base commit, selected mode/profile, and effective policy digest.
2. High-level result: clean, findings present, repairs verified, review required, verification failed, or incomplete.
3. Scanner coverage: run, passed, failed, unavailable, skipped, and timed-out checks.
4. Findings grouped by severity and category.
5. For each finding: evidence, file location, confidence, risk, recommendation, and status.
6. Repair plan and files expected to change.
7. Patch summary with additions/deletions and diff digest.
8. Verification results including baseline comparison and any remaining failures.
9. Approval decisions and protected actions not taken.
10. Explicit limitations: unavailable tools, skipped suites, unverified assumptions, and known blind spots.

### 15.1 Sample summary

```text
CodeMend run: RF-20261019-001
Repository: ./example-project
Base: 7c0a9f1
Mode: assist | Profile: production

Result: REVIEW REQUIRED
Findings: 2 high, 3 medium, 5 low
Checks: 12 passed, 1 failed, 2 unavailable
Candidate patch: 3 files changed (+28 / -7)
Verification: FAILED — integration test suite did not pass

No changes were written to the original branch.
Run `codemend diff RF-20261019-001` to inspect the patch.
Run `codemend report RF-20261019-001 --format markdown` for the full report.
```

Do not use “fixed” or “secure” unless the evidence justifies that exact claim. Prefer “candidate patch generated”, “checks passed”, and “human review required”.

---

## 16. GitHub integration

GitHub integration should be an adapter, not a dependency of the local workflow.

### 16.1 Capabilities

- Resolve repository and ref.
- Clone/fetch using existing authentication.
- Create a dedicated repair branch from a recorded base commit.
- Upload reports as local artifacts.
- Optionally create a pull request after a diff preview and explicit approval.
- Attach Markdown summary and relevant test evidence without exposing secrets or sensitive code snippets.

### 16.2 Restrictions

- No direct commits to protected/default branches.
- No force-push.
- No automatic merging.
- No releases, package publication, or deployment.
- No creation or modification of repository secrets.
- No modification of GitHub Actions/workflows without high-risk review.
- Respect repository scope and least-privilege credentials.
- Revalidate the base branch head before pushing; if it moved, stop and rebase/re-plan explicitly rather than silently changing the patch's context.

### 16.3 PR quality gate

Before PR creation, validate:

- Patch digest matches the reviewed candidate.
- Required checks are complete and passing.
- The intended base and head refs are displayed.
- No blocked files or secrets appear in the diff.
- Title and body accurately state what was changed and which checks ran.
- The PR does not state that unrun tests passed.

---

## 17. Performance, reliability, and cancellation

- Set an overall run budget and per-command timeout.
- Cancel child process groups on timeout or user interruption.
- Bound stdout/stderr capture and file sizes.
- Avoid loading an entire large repository into memory.
- Use streaming file traversal and ignore generated directories.
- Cache scanner discovery results only when keyed by repository state and tool version.
- Do not reuse potentially stale verification results after a patch changes.
- Make run state resumable, but revalidate repository commit, patch digest, policy digest, and sandbox availability before resuming.
- Use atomic writes for reports and config files.
- Handle Ctrl+C by terminating permitted child processes, recording interruption, and preserving the original source state.
- Provide clear behavior for inaccessible files, permissions errors, symlink loops, and non-UTF-8 content.

---

## 18. Project directory structure

Start with a modular monolith. Split into separate services only if scale later requires it.

```text
repofixos/
├── pyproject.toml
├── README.md
├── LICENSE
├── SECURITY.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── .gitignore
├── .pre-commit-config.yaml
├── src/
│   └── repofix/
│       ├── __init__.py
│       ├── __main__.py
│       ├── cli/
│       │   ├── app.py
│       │   ├── commands/
│       │   │   ├── audit.py
│       │   │   ├── fix.py
│       │   │   ├── github.py
│       │   │   ├── report.py
│       │   │   └── config.py
│       │   ├── prompts.py
│       │   └── rendering.py
│       ├── core/
│       │   ├── models.py
│       │   ├── enums.py
│       │   ├── errors.py
│       │   ├── state_machine.py
│       │   ├── policy.py
│       │   ├── budgets.py
│       │   └── events.py
│       ├── repository/
│       │   ├── context.py
│       │   ├── discovery.py
│       │   ├── git.py
│       │   ├── worktree.py
│       │   └── patch.py
│       ├── scanners/
│       │   ├── base.py
│       │   ├── registry.py
│       │   ├── python.py
│       │   ├── javascript.py
│       │   ├── dependency.py
│       │   ├── secrets.py
│       │   └── sast.py
│       ├── repair/
│       │   ├── triage.py
│       │   ├── planner.py
│       │   ├── orchestrator.py
│       │   ├── patch_review.py
│       │   └── verification.py
│       ├── providers/
│       │   ├── base.py
│       │   ├── opencode.py
│       │   └── mock.py
│       ├── execution/
│       │   ├── commands.py
│       │   ├── allowlist.py
│       │   ├── environment.py
│       │   └── sandbox.py
│       ├── persistence/
│       │   ├── database.py
│       │   ├── migrations.py
│       │   ├── repositories.py
│       │   └── artifacts.py
│       ├── reports/
│       │   ├── markdown.py
│       │   ├── json_report.py
│       │   └── sarif.py
│       └── security/
│           ├── redaction.py
│           ├── path_validation.py
│           ├── secret_detection.py
│           └── audit.py
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── security/
│   ├── fixtures/
│   │   ├── clean_repo/
│   │   ├── buggy_repo/
│   │   └── malicious_repo/
│   └── end_to_end/
├── docs/
│   ├── architecture.md
│   ├── threat-model.md
│   ├── policy-reference.md
│   ├── provider-setup.md
│   └── troubleshooting.md
└── examples/
    ├── repofix.toml
    └── sample-report.md
```

The tree is a target layout, not a requirement to create empty files just to match it. Introduce modules as the corresponding capabilities are implemented.

---

## 19. Testing strategy for CodeMend itself

The repair system must be tested against good, bad, adversarial, and ambiguous repositories.

### 19.1 Unit tests

- Config parsing, precedence, validation, and hard-policy enforcement.
- Severity/risk mapping and stable finding IDs.
- Finding de-duplication and report serialization.
- Patch path validation, traversal rejection, symlink escape prevention, and patch size limits.
- Secret redaction across text, exceptions, command output, and provider requests.
- State transitions and illegal-transition rejection.
- Exit code mapping.
- Command argument construction without shell injection.
- Budget enforcement and timeout handling.
- SQLite migrations and transactional updates.

### 19.2 Integration tests

- Temporary local Git repositories and worktrees.
- Repositories with clean, dirty, detached-head, shallow-clone, submodule, and unusual-filename cases.
- Scanner discovery when tools are installed, missing, or return malformed output.
- Failed commands, timeouts, high-volume output, and Ctrl+C cancellation.
- Provider timeout, invalid structured output, refusal, and unavailable provider.
- Resume after process interruption.
- Verification comparison between baseline and candidate.

### 19.3 Security regression tests

- Prompt injection in README, comments, test logs, issue text, and scanner output.
- Path traversal and symlink attacks.
- Shell metacharacters in repository paths, branch names, filenames, and finding messages.
- Secret canaries to prove no raw credential reaches logs or model context.
- Malicious scripts that try to access host home, SSH keys, cloud credentials, network, or Docker socket.
- Attempts to remove tests, disable checks, alter safety configuration, or modify audit artifacts.
- Excessive files, deeply nested paths, huge files, binary files, and Unicode edge cases.
- Failed verification must never produce a “verified” status.

### 19.4 End-to-end acceptance tests

Create fixture repositories with known defects and an expected outcome. For each test, establish that CodeMend:

1. Detects the fixture defect or clearly records a coverage limitation.
2. Produces the expected finding classification within defined tolerance.
3. Generates a constrained candidate patch when supported.
4. Does not modify the original branch/worktree.
5. Runs the expected verification checks.
6. Rejects a deliberately failing patch.
7. Emits a truthful report and stable exit code.

Use recorded/mock provider responses for most deterministic tests. Keep a small optional integration suite for real provider checks; do not make every unit test depend on network access or paid tokens.

---

## 20. Quality gates and production-readiness checklist

A release is not production-ready until the relevant gates below pass.

### 20.1 Correctness

- [ ] State machine rejects illegal transitions.
- [ ] No source modifications occur during `scan` or `audit`.
- [ ] Original worktree and uncommitted changes are preserved.
- [ ] Verification results are based on actual process results.
- [ ] A candidate patch cannot self-approve.
- [ ] Failed or skipped checks cannot be reported as passes.
- [ ] Resume revalidates the base commit and patch digest.

### 20.2 Security

- [ ] Sandbox behavior is tested on each supported platform.
- [ ] Untrusted code never executes on the host without explicit operator acknowledgement and policy handling.
- [ ] Commands use validated argument arrays and avoid shell interpolation.
- [ ] Secret redaction is tested with canary values.
- [ ] Repository content cannot override policy or authorize privileged actions.
- [ ] Path traversal and symlink escapes are blocked.
- [ ] No tokens or raw secrets are written to logs or reports.
- [ ] No automatic push, merge, deploy, or destructive migration exists in the standard flow.
- [ ] Dependency and binary supply-chain controls are documented.

### 20.3 Reliability

- [ ] Timeouts and resource limits apply to external commands.
- [ ] Ctrl+C leaves the original repository safe.
- [ ] SQLite schema upgrades are tested.
- [ ] Artifact writes are atomic or recoverable.
- [ ] Scanner absence is reported as incomplete coverage.
- [ ] Windows, Linux, and macOS CI jobs cover core behavior.

### 20.4 User experience

- [ ] `--help` examples are valid and tested.
- [ ] A first-run doctor command explains missing prerequisites.
- [ ] Progress messages distinguish scan, patch, verification, and approval.
- [ ] Diff review is clear and useful.
- [ ] Reports explain what was and was not verified.
- [ ] Non-interactive usage has documented approval behavior.
- [ ] Error messages show safe next steps without dumping secrets.

### 20.5 Release engineering

- [ ] Reproducible package build and dependency lock process.
- [ ] Test suite, formatter, linter, type checks, and security checks pass.
- [ ] Versioning and changelog policy exists.
- [ ] Security disclosure and vulnerability-handling process exists.
- [ ] Supported platform matrix and limitations are published.
- [ ] Backup/retention behavior is documented.

---

## 21. Implementation sequence

Implement in controlled layers. Do not start with a fully autonomous agent before repository safety, subprocess control, and verification are trustworthy.

### Phase 1 — CLI foundation and safety primitives

Deliver:

- Package structure and CLI entry point.
- `codemend doctor`, `codemend init`, `codemend config validate`.
- Repository discovery, Git status collection, clean/dirty detection.
- Safe subprocess runner with argument arrays, timeouts, output caps, and cancellation.
- Path validation, redaction utilities, structured logs, SQLite schema/migrations.
- Unit and security regression tests for core primitives.

Exit gate: the tool must not modify a source repository, and command execution must be bounded and auditable.

### Phase 2 — Deterministic audit engine

Deliver:

- Language/ecosystem discovery.
- Scanner plugin contract and registry.
- Initial adapters for common Python and JavaScript/TypeScript workflows plus generic Git and dependency checks.
- Finding normalization, deduplication, severity/confidence model.
- `scan`, `audit`, `history`, and Markdown/JSON reports.
- Baseline command and test capture.

Exit gate: repeatable audit runs, trustworthy status reporting, and clear coverage gaps without a model provider.

### Phase 3 — Patch workspaces and verification

Deliver:

- Isolated repair worktree creation/cleanup.
- Patch generation/application and path/scope validation.
- Candidate diff rendering.
- Baseline-versus-candidate verification.
- `diff`, `verify`, `reject`, and recovery behavior.

Exit gate: a failed or malicious candidate cannot touch the original worktree or be marked verified.

### Phase 4 — Provider-assisted planning and repair

Deliver:

- Provider interface and mock provider.
- Optional OpenCode CLI adapter with explicit configuration and health checks.
- Structured repair plan and patch proposal schemas.
- Bounded prompt context with secret redaction and untrusted-content framing.
- Retry, time, context, file, and diff budgets.
- Human approval flow and risk-tier enforcement.

Exit gate: all provider output is treated as untrusted, schema-validated, constrained, and verified by deterministic tools.

### Phase 5 — Sandboxed execution and safe automation

Deliver:

- Supported sandbox backend(s), isolated environment, and resource/network restrictions.
- Safe discovery and execution of project checks.
- `safe-auto` mode for approved low-risk classes.
- Adversarial integration tests for malicious repository fixtures.

Exit gate: no unattended code execution without the configured sandbox, and no R2/R3/R4 acceptance under low-risk auto rules.

### Phase 6 — GitHub workflow and hardening

Deliver:

- GitHub repository adapter using supported local auth flow.
- Branch creation and base-head revalidation.
- PR preview/create behind explicit approval.
- SARIF export and CI integration guide.
- Packaging, platform matrix, upgrade guide, and security documentation.

Exit gate: no protected-branch write, force-push, merge, or deploy path; all remote changes must be explicit and auditable.

### Phase 7 — Release candidate

- Run full test matrix on Windows, Linux, and macOS.
- Conduct a threat-model review and independent code review.
- Audit dependency licenses and known vulnerabilities.
- Test recovery after forced process termination and disk errors.
- Publish supported features, limitations, configuration reference, and a signed/checksummed release artifact where feasible.

---

## 22. Initial `README.md` user-facing promise

Use a promise no broader than what the implementation proves:

> CodeMend audits a repository, prioritizes evidence-backed findings, and can prepare candidate fixes in an isolated workspace. It verifies proposed changes using configured checks and provides a reviewable report. It does not guarantee detection of every defect, and it will not push, merge, deploy, or perform destructive operations without explicit authorization.

Quick-start instructions should be added only after the actual install and sandbox setup steps have been verified on each supported platform. Do not advertise features that exist only in the architecture document.

---

## 23. Definition of done for a repair run

A repair run is complete only when all applicable items are true:

- [ ] Repository identity and base commit are recorded.
- [ ] Effective safety policy is recorded.
- [ ] Applicable checks ran, with unavailable/failed/skipped checks explicitly represented.
- [ ] Each candidate patch is scoped and passes patch-integrity validation.
- [ ] Secret and protected-path checks ran against the diff.
- [ ] Required verification checks ran against the candidate patch.
- [ ] No mandatory verification check is marked failed or unknown for a “verified” result.
- [ ] The final decision follows the configured risk and approval policy.
- [ ] Original source changes remain preserved.
- [ ] The final report and audit events are written.
- [ ] The report accurately distinguishes verified fixes from proposed/unverified changes.

A repair run may still be complete when it fails to repair the code. In that case, it must report the blocker and preserve the evidence rather than manufacturing a success state.

---

## 24. Recommended first executable milestone

The first build should deliver a dependable **read-only auditor**, not an unrestricted repair agent. Build and test the core trust boundaries before adding model-driven edits.

The minimum end-to-end vertical slice should:

1. Accept a local Git repository path.
2. Record the current commit and Git status.
3. Detect project type and available test/lint/security commands.
4. Run only policy-approved scanners with timeouts and redacted output.
5. Normalize and de-duplicate findings.
6. Generate a Markdown and JSON report.
7. Return a truthful exit code.
8. Prove via tests that the original repository remained unchanged.

Only after that slice is reliable should patch generation, sandboxed verification, provider integration, automatic acceptance, and GitHub pull requests be enabled.

---

## 25. Final product rule

**No evidence, no claim. No sandbox, no unattended execution. No passing verification, no verified repair. No explicit authorization, no remote or destructive action.**
