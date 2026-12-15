# CodeMend — Core Architecture Report

**Target:** `C:\Users\himan\Downloads\CodeMend-main\CodeMend-main` (inner repo, branch `master`, HEAD `9367fbd`)
**Generated:** 2026-12-06, by static code exploration (three parallel codebase surveys + repo docs). No code was executed or modified.

> **Baseline correction (2026-12-06, post-hoc):** the audited tree is a **stale, diverged snapshot** — local `master` is 373 commits behind `origin/main` (`70f532e`) and shares **no merge base** with it. The current codebase lives on `origin/main`, checked out at `wt-p01` (integration branch `integration/p01-20261205`, which additionally integrates all 16 open PRs; see `wt-p01\docs\engineering-status.md`). Delta vs this report: PR-review functionality merged (#63/#64: `repofix github review`, cross-file KALDRAX mode), security hardening wave (workspace no-follow access, artifact confinement, Docker timeout kill, prefetch sealing), lockfile/CVE fixes (opentelemetry-api, certifi), CI rework, `pr_review` suite and benchmark docs. Module responsibilities and data model are unchanged as described here; LOC/test counts and the security section should be re-measured against `origin/main` before relying on them. Load-bearing counts: **mypy strict clean / 131–133 files, 1114 passed / 39 skipped**, per the integration log.

---

## 1. Executive summary

CodeMend (`codemend`, package `autofix_os`) is a **terminal-first, local-first code analysis and independently verified repair CLI**: it scans a repository for defects, vulnerabilities and secrets, records findings in a durable local SQLite store, and — in repair modes — prepares bounded, policy-controlled fixes inside disposable Git worktrees, then re-verifies them independently before anything can be applied or published.

The product is the command, its output, its exit codes, and the state it keeps. There is no required server: the FastAPI/dashboard code still in `src/` is **legacy** and explicitly outside the release.

- **Scale:** ~27,900 lines of Python across 29 packages under `src/autofix_os/`; 111 test files.
- **Entry points:** `codemend`, plus legacy aliases `autofix` and `repofix` → `autofix_os.cli.main:main` (Typer). Python ≥ 3.11.
- **Status (per its own README):** phased implementation, not yet production-ready.
- **Working tree:** `master` has uncommitted modifications in `AGENTS.md`, `src/autofix_os/github/publish.py`, `src/autofix_os/github/runner.py`, `tests/integration/test_github_publish.py` (last commit: CRLF/LF blob-restore fix in `GitHubPublisher._materialize_patch`).

## 2. Architectural shape

Layered, service-oriented, pragmatically enforced (not strict clean architecture):

```text
Terminal: codemend CLI (Typer + Rich)            cli/
  global flags, --json documents, exit codes 0-9
        |
        v
Application services (use cases)                 application/
  ScanService / RepairService / ApplyService / QueryService /
  LifecycleService / ExportService / GitHubService / BackupService
        |
        +--------------------+-------------------------+--------------------+
        v                    v                         v                    v
 Scanners & findings    Verification engine        Local durable state    Publication
 scanners/, findings/   verification/ + sandbox/   SQLite + artifacts     github/ (gh + git)
        |                    |                     persistence/, db/           |
        |                    v                     audit/ (hash chain)          |
        |              Isolated Git worktree              |                     |
        |              repository/git_adapter.py          |                     |
        +--------------------+-------------------------+----------------------+
                                   v
              Report / verified patch / optional draft PR
```

Supporting layers: `llm/` (optional model providers, lazy, consent-gated), `diagnosis/` + `planning/` (LLM use cases), `policy/` + `patching/diff_policy.py` (eligibility, risk tiers, diff constraints), `orchestration/` (two state machines), `security/` (redaction, path safety, child env), `config/` (strict pydantic schema + hierarchical loader), `telemetry/`, `artifacts/`.

Key layering facts:

- `domain/` is **thin**: only the error taxonomy (`AutoFixError` + typed subclasses) and stable exit codes 0–9. Entities live in `db/models.py` (ORM) and `schemas/` (pydantic).
- CLI modules sometimes reach across layers directly (e.g. `cli/commands.py` imports `persistence.database`, `db.models`, `policy.policy`). Pragmatic, not enforced.

## 3. Module map

| Package | LOC | Responsibility | Key modules/symbols |
|---|---:|---|---|
| `application/` | 4,253 | Use-case services the CLI calls | `ScanService.execute_scan`, `RepairService.execute_repair_for_finding`, `ApplyService.apply_verified_patch`, `QueryService`, `LifecycleService`, `ExportService` (text/md/JSON/SARIF), `GitHubService`, `BackupService` |
| `scanners/` | 3,984 | Scanner contract, registry, validated matrix, subprocess broker, adapters | `adapter.py`, `broker.py::run_command`, `registry.py::select_scanners`, `matrix.py`, `*_adapter.py` |
| `cli/` | 3,248 | Typer commands, global options, Rich rendering, doctor probes | `main.py` (`_DomainErrorGroup`, `CLIContext`), `commands.py`, `spec_commands.py` (`resolve_config` — the single place global flags are applied), `doctor.py` (~880 lines), `render.py` |
| `sandbox/` | 2,471 | One execution seam for repo-controlled commands | `executor.py` (`ProcessExecutor` / `ContainerExecutor`), `container_broker.py`, `preflight.py::require_repair_sandbox` (fail-closed), `prove.py`, `seam.py` |
| `llm/` | 2,386 | Provider protocol, budgets, output contract, real HTTP provider | `llm.py` (`LLMProvider`, `NullLLMProvider`, `MockLLMProvider`, `DataSharingPolicy`), `openai_compat.py` (`OpenAICompatibleProvider`, `build_llm_provider`), `contract.py` (`validate_provider_output`, fail-closed), `budget.py` (`BudgetLedger`), `opencode.py` |
| `verification/` | 1,873 | Independent verification engine + gate | `engine.py::VerificationEngine.verify_attempt` / `verify_run`, `gate.py` (`verified` / `partially_verified` / `rejected` / `inconclusive`) |
| `github/` | 1,636 | All GitHub I/O via argv-only `git`/`gh` | `runner.py` (`SubprocessRunner`, minimal env), `api.py` (`GhApiClient`), `publish.py` (`GitHubPublisher` — gates, idempotency, draft PRs) |
| `orchestration/` | 1,263 | Two state machines + legacy executor | `state_machine.py` (task-level), `run_state_machine.py` (`RunState`, `EDGE_GUARDS`, `TransitionContext`), `repair_executor.py` (legacy), `leases.py` |
| `config/` | 799 | Strict config schema, loader, paths, redaction | `schema.py` (`AutoFixConfig`, `extra="forbid"` everywhere), `loader.py` (precedence chain, `sanitize_repo_policy`), `profiles.py` (spec↔internal modes), `paths.py` (platformdirs) |
| `security/` | 733 | Redaction, path safety, binary policy, child env | `redaction.py::SECRET_PATTERNS` (single source), `path_safety.py` (`ALWAYS_PROTECTED_PATTERNS`, traversal rejection), `binary_policy.py`, `env.py::build_child_env` |
| `api/` | 735 | **Legacy** FastAPI surface | `routes.py`, `workspace_routes.py` (not part of the terminal-first release) |
| `audit/` | 600 | Tamper-evident audit chain | `audit.py::record_event` / `verify_chain` (HMAC-SHA256 chain + external `audit_heads` anchor), `chain_key.py` |
| `dashboard/` | 503 | **Legacy** HTML dashboard | `routes.py`, `template.py` |
| `repository/` | 483 | Local Git adapter | `git_adapter.py` (`get_status`, `create_worktree`, `apply_patch_to_new_branch`, `assert_safe_git_config`) |
| `artifacts/` | 454 | Artifact storage with SHA-256 | `registry.py` (`ArtifactRegistry`, `compute_sha256`) |
| `findings/` | 431 | Normalization, fingerprinting, dedup, lifecycle | `models.py`, `normalizer.py`, `fingerprint.py`, `lifecycle.py` |
| `db/` | 412 | SQLAlchemy ORM models + legacy session | `models.py` (21 tables), `session.py` (legacy web engine) |
| `patching/` | 393 | Unified-diff generation/application + diff policy | `patcher.py`, `diff_policy.py`, `tools.py` |
| `persistence/` | 262 | Hardened SQLite engine + run-record writers | `database.py` (`create_sqlite_engine`, `ensure_schema`), `run_records.py` (`record_plan`, `record_approval`, `record_command`, `patch_digest`) |
| `policy/` | 170 | Repair eligibility, high-risk categories, risk tiers | `policy.py` (`eligible_for_autorepair`, `policy_digest`), `risk_tiers.py` (R0–R4) |
| `auth/` | 149 | **Legacy** API RBAC (default-deny) | `auth.py` |
| `discovery/` | 146 | Language/manifest detection | `language_detector.py`, `manifest_parser.py` |
| `planning/` | 118 | LLM repair planning | `engine.py::PlanningEngine.create_repair_plan` |
| `diagnosis/` | 117 | LLM diagnosis | `engine.py::DiagnosisEngine.diagnose_finding` |
| `schemas/` | 114 | Pydantic contracts for LLM output | `diagnosis.py`, `planning.py` |
| `domain/` | 81 | Errors + exit codes | `errors.py`, `exit_codes.py` (`ExitCode` 0–9) |
| `telemetry/` | 65 | Structured logging, redaction, ANSI stripping | `logging.py` |
| `prioritization/` | 0 | **Empty placeholder** — ranking lives inline in `cli/spec_commands.py` and `query_service.py` | — |

## 4. End-to-end flows

### 4.1 Scan (`codemend scan` / `codemend audit`)

1. `scan_cmd`/`audit_cmd` → `spec_commands.resolve_config(...)`: precedence **defaults → user `config.toml` → repo `.autofix.toml` (sanitized: repo policy may only *narrow* operator policy) → env vars → CLI overrides**. Profiles map spec modes (`audit|assist|safe-auto|security`) to internal modes (`report|propose|autofix`).
2. `ScanService.execute_scan(db, target_path, mode)`:
   - Git preflight (`get_status` + `assert_safe_git_config`, which refuses repos with `filter.*`/`core.hooksPath`/`alias.*` — code-execution-via-repo guard); captures base commit SHA.
   - Creates/reuses `Repository`; inserts `AnalysisRun(status="running")` stamped with `policy_digest` (SHA-256 of redacted effective config) and `matrix_id`; `scan_started` audit event; run-state walk `CREATED→PRECHECK→DISCOVER→BASELINE_SCAN`.
   - `select_scanners(config.scanners.enabled)` builds adapters; unknown ids raise `ConfigurationError` (never silently scans with fewer tools).
   - Each adapter runs through `scanners/broker.run_command` inside `scanner_seam_scope(executor)`: allowlisted child env, fixed cwd, timeout, bounded output, process-group kill on timeout; container runtime when in force. Wall-clock cap 900 s per scan.
   - Raw stdout/stderr → redacted `Artifact` (SHA-256) + `ScannerExecution` row; findings normalized, fingerprinted, deduplicated with provenance into `Finding` + `FindingEvidence` rows.
3. Exit code from severity threshold (`policy.failure_severity_threshold`, default `high` → exit 3) and required-scanner failures/timeouts (→ exit 4); `scan_completed` audit event; Rich table or `--json` document.

### 4.2 Repair (`codemend repair` / `fix` / `run`)

1. Policy eligibility gate: `eligible_for_autorepair(category, confidence, severity, allowlist)` — requires high confidence and an allowed category/severity.
2. `require_repair_sandbox(config)` — **fail-closed before any side effect**: for `docker`, the CLI must resolve, the daemon must answer and the image must be present; `process` is accepted with a warning (trusted-local, not isolation). Refusal → exit 9.
3. `RepairTask` + `RepairAttempt` created; isolated Git worktree at the captured base SHA (`autofix/repair-<id>` branch).
4. Diagnosis (`DiagnosisEngine`) and planning (`PlanningEngine`) call the LLM provider, built **lazily** on first use — scan-only runs never need a valid `[llm]` section. Plans are persisted as **versioned** `Plan` rows (`record_plan`; replan adds a new version with `replan_reason`, never overwrites).
5. Candidate patch: deterministic `ruff check --fix <finding.file>` + `ruff format <finding.file>` through the sandbox executor (scoped to the finding's own file), or a caller-supplied diff; each invocation recorded as a `CommandRecord`. No diff → attempt `unresolved`.
6. Diff policy gate (`patching/diff_policy.py`): protected paths, file/line budgets (default max 20 files / 500 lines), binary rejection; patch persisted as candidate `PatchArtifact` with SHA-256.
7. Run-state walk `TRIAGE→PLAN→APPLY_CANDIDATE→VERIFY` with **guards re-verified at each edge** (policy digest, base commit, sandbox, approval identity); then independent verification (§4.3).
8. Terminal state from the gate: `verified` / `rejected` / `unresolved`. On rejection with attempts remaining: `VERIFY→REJECTED→REPLAN→PLAN` (new plan version; rejected attempt and its checks are kept). Worktree removed in `finally`.

`--no-model` semantics: provider `none` (`NullLLMProvider`, never the test double), no diagnosis fabricated, deterministic fixers still run; uncovered findings end `unresolved` with `NO_DETERMINISTIC_FIXER_REASON`, exit 5; no plan row written.

### 4.3 Independent verification (`codemend verify --run R`)

`VerificationEngine.verify_attempt` / `verify_run` creates a **fresh worktree at the stored base SHA for every attempt**, applies the stored patch artifact, and re-runs checks from scratch — it never trusts the repair attempt's own worktree:

- patch integrity, base freshness, apply, diff policy, workspace hygiene (unexpected files), syntax, tests (baseline vs candidate), origin-scanner rescan, secret rescan, new high/critical findings.
- `gate.py` aggregates to `verified` / `partially_verified` / `rejected` / `inconclusive`; **required skipped or inconclusive checks never verify**.
- Results: `VerificationCheck` rows + report artifact; `PatchArtifact.status` and `Finding.status` updated. Exit 0 only for fully verified; otherwise 5.

### 4.4 Accept / apply (`codemend accept` / `apply`)

`ApplyService.apply_verified_patch` is the only write-to-branch path. It refuses unless: the latest `PatchArtifact` is `verified` (with its `Artifact` row), the attempt is verified, the finding is `repaired`; an `Approval` exists whose `patch_digest` matches the **exact patch bytes**; and the base commit is unchanged. The `APPROVAL_REQUIRED→APPLY_CANDIDATE` guard is enforced with typed refusal reasons mapped to exit codes (`MISSING_APPROVAL`→8, `BASE_COMMIT_MOVED`→5, `POLICY_CHANGED`→8). The patch is materialized on a new branch in a temp worktree — the source checkout is never touched.

### 4.5 GitHub publication (`codemend github publish`)

Gated on: attempt verified, checked patch artifact, real base SHA, non-default target branch, and policy `approval.create_pull_request == "allow"`. Then `GitHubPublisher`:

1. Fresh `git clone --no-checkout` into a temp dir; remote URL validated (rejects self-referential remotes, option-injection, control chars).
2. `git ls-remote` revalidation of the remote base (fail-closed); patch SHA-256 attestation re-checked; diff policy re-applied to the clone.
3. Checkout base SHA, apply patch (blob-restore for LF fidelity), commit on `autofix/...` branch; **non-force push of `refs/heads/autofix/*` only**.
4. Draft PR via `gh pr create` (markdown-escaped, secrets-redacted title/body); idempotency key + PR URL recorded; existing PRs detected.

No auto-merge, no deploy, no force push. Auth is delegated entirely to the `gh` credential store — the code never handles a token. Tested against a local bare remote + fake `gh` shim; **not** against a live GitHub remote.

## 5. State and data model

**Store:** SQLite via SQLAlchemy, hardened in `persistence/database.py` (`journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `pool_pre_ping`). `ensure_schema()` self-heals missing tables/columns for dev state dirs; Alembic (6 migrations, tip `c4e1a7d90b23`) is the sanctioned migration path.

**Location:** platformdirs data dir (`AutoFixOS` app name), e.g. `%LOCALAPPDATA%\AutoFixOS\...\autofix.db` on Windows; artifacts under `data_dir/artifacts`, worktrees under `data_dir/worktrees`. State does **not** live inside the scanned repository. Overridable via `AUTOFIX_CONFIG_DIR` / `AUTOFIX_DATA_DIR`. DB and artifacts are **not encrypted**.

**21 ORM tables** (`db/models.py`) + the non-ORM `audit_heads` anchor:

| Area | Tables |
|---|---|
| Scan | `repositories`, `analysis_runs` (base SHA, run_type, matrix_id, policy_digest), `scanner_executions` (redacted argv, checksum, duration) |
| Findings | `findings` (fingerprint, severity, status, commit_sha), `finding_evidence` (per-observation provenance) |
| Repair | `repair_tasks`, `repair_attempts`, `patches`, `patch_artifacts` (candidate→verified/rejected), `verification_checks` (baseline vs candidate results) |
| Run ledger | `plans` (versioned, replan_reason), `approvals` (bound to patch digest), `commands` (argv as JSON, redacted bounded excerpts) |
| Evidence & audit | `artifacts` (SHA-256, redaction state), `audit_events` (hash-chained) |
| Publication/ops | `idempotency_keys`, `webhook_deliveries`, `credential_refs` (references only, never values) |
| Legacy web | `organizations`, `users`, `memberships` |

**Audit chain:** `record_event` links `prev_hash → entry_hash = HMAC-SHA256(key, canonical(entry))` per repository and writes an `audit_heads` anchor in the same transaction, so deleted tails/wiped tables are detectable. Key: `<config_dir>/audit-chain.key` or `AUTOFIX_AUDIT_KEY` (hex, rotation-safe). `verify_chain` reports `ok | broken | unverifiable` — a missing key is never silently "ok". Documented limits: sound for single-writer SQLite; a writer holding the key can forge.

## 6. LLM integration

- **Optional and lazy.** Default provider `none`; `mock` is an explicit test-only opt-in (never a silent fallback). Factory `build_llm_provider` maps `openai|custom|ollama` → `OpenAICompatibleProvider` (httpx, `/chat/completions`), `opencode` → local CLI provider, `none` → `NullLLMProvider`; `anthropic` is explicitly unsupported.
- **Consent gate:** `llm.data_sharing_consent` must be true before any request. API key only in the `Authorization: Bearer` header, never logged or persisted.
- **Budgets:** `BudgetLedger` preflight-refuses and post-settles against per-run cost caps; token estimation + price table (exact → longest-prefix model match); bounded retries for 429/5xx; timeouts never retried.
- **Output treated as untrusted:** `llm/contract.py` admits provider output fail-closed — rejects unknown fields, wrong types, oversized payloads, and **control channels** (approval/verification/policy/path-selection/shell-command keys at any depth). Violations degrade to the deterministic no-model path instead of using partial output. Prompts fence repo content as `UNTRUSTED DATA`; `DataSharingPolicy` excludes `.env*`, `*.pem`, `*.key`, `secrets/*`, etc.

## 7. Policy and approval model

Two layers:

1. **`policy/`** — high-risk categories (auth/crypto/secrets/migration/ci/deploy/infra), auto-repair eligibility (high confidence required), and **risk tiers R0–R4** (`risk_tiers.py`): R0/R1 may be accepted unattended; R2+ require approval; R3/R4 never unattended. `policy_digest()` stamps runs with the redacted-config hash so results are tied to the configuration that produced them.
2. **Diff policy** (`patching/diff_policy.py` + `security/path_safety.py` + `security/binary_policy.py`) — default-deny on protected paths (`tests/**`, `.github/workflows/**`, `pyproject.toml`, `conftest.py`, `.env*`, `*.pem`, …), size budgets, fail-closed binary rejection.

Approvals are durable `Approval` rows bound to the exact patch digest; the acceptance command refuses to materialize a patch whose digest differs from the approved one. Exit codes are a stable contract: 0 success, 2 config, 3 policy/threshold, 4 scanner failure, 5 unverified/rejected, 6 cancelled, 7 auth/provider, 8 approval required, 9 sandbox unavailable.

## 8. Security model

- **Execution:** one sandbox seam for all repo-controlled commands (tests, `py_compile`, patch tooling). `ContainerExecutor`: disposable Docker container, no network, non-root, read-only root, dropped capabilities, memory/CPU/PID limits, scrubbed env. `ProcessExecutor`: host, explicit trusted-local opt-in. Preflight is fail-closed; `codemend sandbox prove` exercises the production path on demand. Caveat documented in the repo: **no adversarial escape attempt has been made against the container boundary.**
- **Subprocess hygiene:** argv-only (`shell=False`), allowlisted child environment, `NO_PROXY=*`, non-interactive git/gh (`GIT_TERMINAL_PROMPT=0`, `GH_PROMPT_DISABLED=1`), process-group kill on timeout, bounded output.
- **Redaction everywhere:** single `SECRET_PATTERNS` list reused by config, LLM prompts, logs (`RedactingFormatter`), stored excerpts (2,000-char cap), PR text. Artifacts carry checksums + redaction state.
- **Repo as adversary:** safe-git-config assertion, path-traversal/symlink/extended-path rejection, protected system trees, C-quoted diff path parsing, model-output contract (§6).

## 9. Notable findings, risks and tech debt

1. **Two parallel repair pipelines.** `application/repair_service.py` (CLI, guarded run-state walk + verification engine) vs. `orchestration/repair_executor.py` (legacy, used by the FastAPI routes). They duplicate worktree/diagnose/plan/patch logic — prime consolidation target.
2. **Two default DB locations.** The CLI uses the platformdirs data dir; raw Alembic and the legacy web layer use `settings.database_url` (`AUTOFIX_DATABASE_URL`, default `sqlite:///./autofix.db` relative to CWD). Easy to migrate/check the wrong database.
3. **Legacy web layer still shipped.** `api/`, `dashboard/`, `auth/`, `main.py` (~1.4k LOC) plus FastAPI/uvicorn runtime dependencies and legacy ORM entities remain, though excluded from the release docs/mypy gate. Their web-layer dependencies are flagged in `pyproject.toml` for removal.
4. **Dead/duplicated config surface.** `prioritization/` is an empty package (ranking lives inline in the CLI); `config/settings.py` (pydantic-settings) duplicates `config/schema.py`; spec modes vs internal modes are bridged only in `config/profiles.py` — every module must know which vocabulary it holds.
5. **Verification is strong but bounded.** Independent fresh-worktree verification, digest-bound approvals and non-force publication are well designed; however the container boundary is unproven against adversarial escape, live GitHub publication is untested, and the DB/artifacts are unencrypted at rest (integrity-only via HMAC chain + SHA-256).
6. **Working-tree state.** Uncommitted changes on `master` touch exactly the publication path (`github/publish.py`, `github/runner.py`) — worth committing/stashing before any release or audit baseline.

## 10. Scanner pipeline

### 10.1 Support matrix (`scanners/matrix.py`, `MATRIX_ID = "phase2.python.v1"`)

The validated matrix is deliberately narrow — **Python only**:

- **Validated (5):** `ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets`.
- **Experimental (7, registered but not validated):** `secrets-regex`, `semgrep`, `gitleaks`, `trivy`, `checkov`, `pyright`, `osv-scanner`.
- **Network-required:** `pip-audit`, `semgrep`, `trivy`, `osv-scanner`.

Each adapter shells out to the real tool (`ruff check --output-format json …`, `bandit -r . -f json -q`, `pip-audit -r <reqs> --format json`, `detect-secrets scan --all-files`, etc.); `secrets-regex` is an in-process 4-pattern regex scan (no entropy analysis). Aliases exist (e.g. `osv` → `osv-scanner`); unknown ids in the enable-list are a hard `ConfigurationError`.

### 10.2 Contract and execution

- `ScannerSpec` (frozen dataclass) declares capabilities, languages, executable, network needs, timeout (default 300 s), output cap (10 MB), parser contract version (`phase2.scanner.v1`) and severity map.
- Every adapter is wrapped by `ContractedAdapter`, which validates results at runtime: wrong status/contract version/malformed findings become an **explicit failed `ScannerResult`, never a clean scan**. Statuses: `completed | not_installed | unsupported | skipped | timed_out | failed`; only `completed` means "ran", and `completed` with zero findings means "clean for that scanner", not "repo is clean".
- `scanners/broker.py::run_command`: new process group/session, `taskkill /T /F` (Windows) or `killpg` SIGTERM→SIGKILL (POSIX) on timeout, allowlisted child env, UTF-8 with replacement, bounded output with an explicit `truncated-output` reason.
- Scanners follow the sandbox runtime through a **context-local seam** (`sandbox/seam.py::scanner_seam_scope`): with a container runtime in force they run inside it; a sandbox in force with no seam is a refusal, never a silent host fallback.

### 10.3 Normalization and dedup (`findings/`)

Adapters emit plain dicts; `normalize_finding` redacts every text field, truncates (title 400 / description 2000 / excerpt 512 chars), maps severity/confidence aliases onto `info|low|medium|high|critical`, and computes a cross-scanner `rule_family` (e.g. bandit B105/B602 ≡ ruff S105/S602) plus `fingerprint = sha256(repository_id | rule_family | path | start_line | title)`. `group_findings()` dedupes by fingerprint, keeps **every** source observation (scanner version, artifact checksum, `EvidenceLocator`, excerpt) and takes max severity/confidence.

Caveats: fingerprints are line-number sensitive (a moved finding won't match its predecessor), and cross-scanner dedup only works through the small alias tables — unknown rules stay scanner-namespaced.

### 10.4 Verification checks in detail (`verification/engine.py` + `gate.py`)

The independent gate runs, in a fresh worktree rebuilt from the persisted base + persisted patch artifact:

1. `patch_integrity` — SHA-256 of the diff vs `PatchArtifact.content_hash` and artifact bytes.
2. `base_commit` — recorded base must equal current HEAD and exist, else `stale`.
3. Baseline test run on the pristine tree (cached per repo+base), then patch applied.
4. `diff_policy` (re-checked), `workspace_check` (only expected files changed + `git diff --check`).
5. `syntax` — `py_compile` on changed `.py` files.
6. `unit_tests` — pytest **inside the executor** with hostile-config overrides (`-P`, `-o addopts=`, fixed `python_files/classes/functions`, JUnit XML). Per-test outcomes compared against baseline: new failures fail; an uncollectable baseline, or a suite that defines tests but collects none, is `inconclusive` (never "verified"); missing suite is `not_applicable` only for low-risk categories.
7. `origin_scanner_rescan` — the finding's origin scanner re-runs; fails if the target rule still fires at the same path or its hit count ≥ baseline.
8. `secret_rescan` — any post-patch secret fails.
9. `new_high_findings` — every enabled network-free scanner rescans; any new high/critical finding fails.
10. `gate.evaluate`: required failed ⇒ `rejected`; required skipped/inconclusive ⇒ `inconclusive`; all required passed/not_applicable ⇒ `verified`. The engine downgrades `partially_verified` to `inconclusive`.

### 10.5 Container sandbox parameters

`ContainerSandboxBroker` runs `docker run --rm --init --network none --memory 512m --cpus 1 --pids-limit 256 --ulimit nofile=256:256 --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges:true --read-only`, with noexec/nosuid tmpfs `/tmp` and `/var/tmp`, repo mounted read-only unless a command needs writes, env scrubbed (no `TOKEN/SECRET/PASSWORD/KEY/CREDENTIAL/AUTH` names), and component-wise forbidden-mount rejection (`.ssh`, `.aws`, `.gnupg`, `docker.sock`, …). `prefetch.py` optionally builds a hash-locked, binary-only wheelhouse on the host (requirements parsed, never executed) so the network-denied container can install pinned dependencies. `prove.py` builds/verifies the pinned scanner-tools image (`scanner-versions.toml`).

### 10.6 Documented limits worth knowing

- Detection is not a guarantee: `secrets-regex` has 4 patterns and no entropy analysis; the validated matrix is Python-only; everything else is experimental.
- The bandit adapter's docstring claims credential redaction but it is not visibly applied to `issue_text` — titles may embed secrets; worth verifying.
- Container path proven on the build machine only; no adversarial escape attempt; the image carries the tool set, not arbitrary project dependencies (prefetch is the mitigation).
- Attempt/replan cap default 3; per-scan wall-clock cap 900 s; candidate pytest budget is `min(900, budget − baseline_duration)`.

---

## Appendix: how this report was produced

Three parallel read-only codebase surveys (CLI/orchestration/config, scanners/repair/verification/sandbox, persistence/LLM/GitHub/security) cross-checked against the repo's own `docs/architecture.md`, plus repo-level stats. Sources: `src/autofix_os/**`, `alembic/versions/**`, `pyproject.toml`, `README.md`, `docs/architecture.md`. No tests were run and no files in the project were modified.
