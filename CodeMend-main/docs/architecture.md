# Architecture

CodeMend is a **local-first, terminal-first** CLI application. It has no
required server component: no HTTP API, no browser UI, no Redis, and no hosted
control plane (spec section 3, spec section 3.2). State lives in a local SQLite
database owned by the operator.

This document maps the specification's intended module boundaries (spec section
3.1) onto the code that actually exists, and states clearly where the two
differ.

## Intended shape

```text
Terminal: autofix CLI
  arguments / prompts / progress / tables / diff / JSON / exit
        |
        v
Application services (use cases)
  policy / repository abstraction / state machine
        |
        +--------------------------+---------------------------+
        v                          v                           v
Local persistent state        Verification engine        Publication
SQLite + artifact store       independent checks         GitHub via gh/git
        |                          |
        |                          v
        |                    Isolated Git worktree
        |                    scanner adapters / tests / patch tooling
        |                    repository content treated as untrusted
        |                          |
        +--------------------------+
                                   v
              Report / verified patch / optional draft PR
```

## Module map

| Spec module | Location | What it actually does |
|---|---|---|
| `cli/` | `cli/main.py`, `cli/commands.py`, `cli/doctor.py`, `cli/render.py` | Typer command declarations and options, Rich rendering, doctor probes. Handlers are thin: parse input, call a service, render, map to an exit code. |
| `application/` | `scan_service.py`, `repair_service.py`, `apply_service.py`, `export_service.py`, `query_service.py`, `lifecycle_service.py`, `github_service.py`, `backup_service.py` | Use cases. `ScanService` orchestrates intake, scanner execution, normalization and persistence. `RepairService` orchestrates repair and calls the verification gate. `BackupService` implements backup, restore and `db check`. |
| `domain/` | `domain/errors.py`, `domain/exit_codes.py` | Error taxonomy (`AutoFixError` and subclasses, each carrying an exit code) and stable exit codes 0-9 (`domain/exit_codes.py:31`). |
| `repository/` | `repository/git_adapter.py` | Local Git: repo detection, HEAD SHA, branch, dirty status, tracked files, worktree create/remove, patch application to a new branch. |
| `discovery/` | `discovery/language_detector.py`, `manifest_parser.py` | Language and manifest detection, ignored-directory handling. |
| `scanners/` | `scanners/adapter.py`, `broker.py`, `registry.py`, `matrix.py`, `*_adapter.py` | Scanner contract, host subprocess runner (process-group kill on timeout), registry + aliases, the validated matrix, and 12 adapters (5 validated, 7 experimental). |
| `findings/` | `findings/models.py`, `normalizer.py`, `fingerprint.py`, `lifecycle.py` | Normalization, fingerprinting, deduplication, lifecycle status. |
| `diagnosis/` | `diagnosis/engine.py` | Builds a sanitized prompt and asks the configured LLM provider for a structured `DiagnosisReport`. |
| `planning/` | `planning/engine.py` | Turns a diagnosis into a structured `RepairPlan`. |
| `patching/` | `patching/patcher.py`, `diff_policy.py`, `tools.py` | Unified-diff generation/application, changed-file listing, diff constraints, narrowly scoped patch tools. |
| `verification/` | `verification/engine.py`, `gate.py` | The independent verification engine: patch integrity, base freshness, apply, diff policy, workspace, syntax, tests, origin rescan, secret rescan, new high/critical findings. `gate.py` aggregates into `verified` / `partially_verified` / `rejected` / `inconclusive`. |
| `policy/` | `policy/policy.py` | Repair eligibility and high-risk classification. |
| `orchestration/` | `orchestration/state_machine.py`, `repair_executor.py`, `run_state_machine.py`, `leases.py` | Finding-level repair transitions, the legacy repair executor, the run-level lifecycle walk (including `REPLAN`, which never erases the failure that caused it), and lease handling. |
| `sandbox/` | `sandbox/executor.py`, `preflight.py`, `container_broker.py` | One execution seam for repository-controlled commands: `ProcessExecutor` (host, explicit trusted-local opt-in) and `ContainerExecutor` (disposable Docker container). `require_repair_sandbox` fails closed unless the configured runtime is genuinely usable. |
| `security/` | `security/env.py`, `path_safety.py`, `redaction.py` | Positive child-environment allowlist, protected-path and traversal checks, and the one shared secret-pattern list. |
| `llm/` | `llm/llm.py`, `llm/openai_compat.py` | Provider protocol, budgets, data-sharing policy, prompt sanitization, output validation, mock provider, and a real OpenAI-compatible HTTP provider. |
| `github/` | `github/runner.py`, `github/publish.py` | Argument-array `git`/`gh` execution, isolated clone, non-force branch push, PR creation, redaction. |
| `persistence/` | `persistence/database.py`, `persistence/run_records.py`, `db/models.py`, `db/session.py` | SQLAlchemy engine/session factory for SQLite with `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, plus the one writer for the run-level `plans`, `approvals` and `commands` records. |
| `artifacts/` | `artifacts/registry.py` | Artifact storage with SHA-256 checksums under the data directory. |
| `audit/` | `audit/audit.py` | Append-oriented audit events (`record_event`). |
| `telemetry/` | `telemetry/logging.py` | Structured logging, secret redaction, terminal-escape sanitization. |
| `config/` | `config/schema.py`, `loader.py`, `paths.py`, `redaction.py`, `settings.py` | Pydantic config schema, hierarchical loader, platform-aware paths, redaction helpers. |

## Request flow: scan

1. `cli/commands.py::scan_cmd` resolves config and opens a DB session.
2. `ScanService.execute_scan` resolves the path, reads Git status, captures the
   base commit SHA (or 40 zeros for a non-Git directory in report mode).
3. A `Repository` row is created or reused; an `AnalysisRun` row is created with
   status `running` and the SHA-256 of the effective, secrets-redacted policy
   (`policy_digest`), so a report can be tied to the configuration that produced
   it; a `scan_started` audit event is recorded.
4. `select_scanners(config.scanners.enabled)` builds adapters; unknown ids raise
   a `ConfigurationError` instead of silently scanning with fewer tools.
5. Adapters call `scanners.broker.run_command(...)`: a plain host subprocess
   with an allowlisted child environment, fixed cwd, timeout, bounded output,
   and a new process group/session so descendants are terminated on timeout.
6. Results are stored as `ScannerExecution` rows plus a raw-output artifact.
7. Raw findings are normalized and deduplicated by fingerprint into `Finding`
   rows.
8. The failure threshold (`policy.failure_severity_threshold`, default `high`)
   decides between exit `0` and exit `3`; required failed/timed-out/missing
   scanners force exit `4`. A `scan_completed` audit event is recorded.

## Request flow: repair

1. `RepairService.execute_repair_for_finding` checks policy eligibility for the
   finding's category, confidence, severity and risk tier.
2. `require_repair_sandbox(config)` refuses before any side effect unless the
   configured runtime is genuinely usable: for `docker`, the CLI resolves, the
   daemon answers and the configured image is present. `"process"` is accepted
   with a warning: it is trusted-local execution, not isolation. The executor
   built here is `ContainerExecutor` or `ProcessExecutor`.
3. A `RepairTask` and `RepairAttempt` are created; state moves
   `queued -> preparing -> diagnosing -> planned -> patching -> verifying ->
   rescanning -> verified | rejected | unresolved`.
   The **run-level** walk in `orchestration/run_state_machine.py` is separate and
   refuses illegal edges: this flow resumes it at `triage` (the scan already
   performed created/precheck/discover/baseline_scan) and advances
   `plan -> apply_candidate -> verify -> accepted_candidate | rejected`.
4. An isolated Git worktree is created at the captured base SHA.
5. Diagnosis and planning call the LLM provider, built lazily by
   `build_llm_provider(config)` on first use (so a scan-only run never needs a
   valid `[llm]` section).
6. Patch generation runs `ruff check --fix <finding.file_path>` and
   `ruff format <finding.file_path>` through the executor, so it is scoped to
   the finding's own file and cannot reformat unrelated files (or the tests).
   It then generates a unified diff; a caller-supplied diff is applied once and
   not re-applied. No diff means the attempt is `unresolved`. Each `ruff`
   invocation is also written as a `CommandRecord` (argv as a JSON list, status,
   exit code, timing and a bounded, redacted excerpt); scanner executions and
   verification checks keep their own tables, so nothing is recorded twice.
7. The diff is checked against the diff policy (file/line budgets, protected
   paths), applied, and persisted as a candidate `PatchArtifact` with a
   SHA-256 before verification.
8. `VerificationEngine.verify_attempt` records `VerificationCheck` rows and a
   report artifact. A patch is not a successful repair until the gate says
   `verified`; required skipped or inconclusive checks never verify.
9. The gate result decides the terminal state and exit code. A verified patch
   keeps its artifact and `diff_ref`; the worktree is removed in `finally`.

`RepairService` writes a `Plan` row when planning finishes (version 1) with its
`tasks`, `risk_labels`, `policy_digest` and `approval_state`. When verification
rejects the candidate and attempt budget remains, the walk goes
`verify -> rejected -> replan -> plan`: version 2 is **added** with a
`replan_reason` naming the failed attempt, version 1 is left untouched, and the
rejected `RepairAttempt` and its `VerificationCheck` rows stay. Replanning does
not silently re-run the same attempt: patch generation in this flow is
deterministic `ruff`, so the next plan is recorded and control returns rather
than repeating an identical diff. `approval_required` is not faked here (it
belongs to the acceptance command) and neither are `report`/`complete` (export's
job).

The acceptance command records the `Approval` for `apply_candidate` with the
SHA-256 of the exact patch text -- the same digest helper the verification
engine uses -- and refuses to materialise a patch whose digest differs from the
approved one.

## Request flow: independent verify

`codemend verify --run R [--finding F]` calls
`VerificationEngine.verify_run(...)`, which creates a **fresh** worktree at the
stored base SHA for every attempt, applies the stored patch artifact, and re-runs
the checks from scratch. It never trusts the repair attempt's own worktree.
Exit is `0` only for a fully verified patch, `5` otherwise.

## Request flow: GitHub publication

`codemend github publish` refuses unless the attempt is `verified`, a checked
patch artifact exists, the base SHA is a real commit, and the target branch is
not the default branch. It then:

1. clones into a temporary isolated directory;
2. checks out the stored base SHA, applies the patch, commits on a dedicated
   `autofix/...` branch;
3. pushes without force;
4. opens a draft PR with `gh pr create` (title/body built from the attempt);
5. records a durable idempotency key plus the remote PR URL.

No auto-merge, no deploy, no force push, and no token is written to the DB.

## Facts the diagram does not show

### 1. Container execution is proven on demand

`require_repair_sandbox` is a fail-closed preflight, not a refusal in principle.
For `docker` it checks that the CLI resolves, the daemon answers and the
configured image is present; if any check fails, repair refuses before creating a
worktree, names the missing precondition, and exits `9`
(`domain/errors.py:48`, `domain/exit_codes.py:31`). When it passes,
`build_executor(config)` returns a `ContainerExecutor` over
`ContainerSandboxBroker`, and `VerificationEngine`'s test/syntax checks plus
`RepairService`'s patch-generation `ruff` calls run inside a disposable
container: no network, non-root, read-only root, dropped capabilities,
memory/CPU/PID limits, component-wise mount validation and a scrubbed
environment.

`"process"` selects the host executor and is accepted with a warning; it is
trusted-local execution, not isolation. `doctor` reports the true guarantee:
usable docker is PASS with the image name in `details`, an unusable docker runtime is ERROR
naming the precondition, process is WARNING.

The scanner tools follow the same decision: with a container runtime in force
they run inside it through the context-local seam (`sandbox/executor.py:9`;
`scanners/broker.py:206`), and the image carries the scanner tools, so a scanner
run in the container is a real run of the operator's tools.

The path was proven on the machine this was built on: the image was built and a
real repository suite ran inside it
(`tests/integration/test_sandbox_container_real.py`,
`tests/integration/test_sandbox_prove_real.py`), and `codemend sandbox prove`
exercises the same preflight and the same executor the repair uses. What that
proof does not cover: no adversarial escape attempt has been made against the
container boundary.

### 2. The LLM provider is real, optional, and lazy

`llm/openai_compat.py` implements `OpenAICompatibleProvider` over `httpx`:
consent gate (`llm.data_sharing_consent`), key/endpoint validation, redacted
context, JSON schema validation, typed errors, request timeout and bounded
retries. The provider default is `none` -- no model at all
(`config/schema.py:123`) -- and `mock`, the deterministic test double, is an
explicit opt-in: `build_llm_provider` never silently falls back to it when a
real provider is requested but misconfigured (`llm/openai_compat.py:660`).

`RepairService` builds the provider on first diagnosis, not in `__init__`, so
`scan`, `run --mode report`, and other read-only commands work even with a
broken `[llm]` section. The legacy `orchestration/repair_executor.py` path no
longer constructs `FakeLLMProvider()`: when no provider is supplied it runs
deterministically, records that model assistance did not run, and produces a
patch only from deterministic fixers. `--no-model` resolves to
`provider = "none"` (`NullLLMProvider`, which refuses to produce output), never
to the test double, which stays test-only (`llm/llm.py:478`).

`--no-model` is one semantics on both flows: no model is contacted, no
diagnosis is fabricated, the deterministic fixers still run, and a finding no
deterministic fixer covers ends `unresolved` with the named reason
`NO_DETERMINISTIC_FIXER_REASON` and exit code 5
(`orchestration/repair_executor.py:78`, `application/repair_service.py:351`,
`domain/exit_codes.py:27`). Under `--no-model` no plan row is written --
nothing was planned -- and the attempt records diagnosis `not_run` and plan
`{"model_assistance": "disabled"}` (`application/repair_service.py:246`,
`application/repair_service.py:277`).

### 3. Publication is real but gated and untested against a live remote

The publication code performs real `git push` and `gh pr create` through
argument arrays. Integration tests use a local bare repository and a fake `gh`
shim; **no live GitHub remote or PR was used**. The branch is always
`autofix/...`, the push is never forced, the PR defaults to draft, and
`allowed_repositories` can restrict targets.

## Legacy web code

`src/autofix_os/api/`, `src/autofix_os/dashboard/`, `src/autofix_os/auth/` and
`src/autofix_os/main.py` implement a FastAPI service, an HTML dashboard, and
role-based authorization from an earlier product specification. They are:

- **not** part of the terminal-first release (spec section 19 item 2);
- **excluded** from the mypy gate (`pyproject.toml`, `[tool.mypy].exclude`);
- **not** documented, advertised, or covered by the supported matrix.

`db/models.py` and `db/session.py` are shared and do contain legacy entities
(`Organization`, `User`, `Membership`, `CredentialRef`, `WebhookDelivery`)
alongside the terminal-first entities. Removing the web code is a separate
decision that has not been made.

## Persistence

SQLite, WAL mode, foreign keys enforced (`persistence/database.py`). The default
location is resolved by `platformdirs` under application `AutoFixOS`; see
[`backup-restore.md`](backup-restore.md) for per-platform paths. State does
**not** live inside the scanned repository by default (spec section 8.1).

Artifacts (raw scanner output, verified patch diffs, verification reports) are
written under the data directory's `artifacts/` subdirectory and referenced by
`Artifact` rows with a SHA-256 checksum. The database and artifacts are not
encrypted.
