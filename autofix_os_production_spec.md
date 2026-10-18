# AutoFix OS — Production Engineering Specification

> **Document type:** Product requirements + architecture + implementation contract  
> **Target:** Production-oriented autonomous code analysis and repair platform  
> **Repository support:** Local Git repositories and GitHub repositories  
> **Operating principle:** Detect broadly, repair conservatively, verify independently, preserve evidence  
> **Critical constraint:** Never represent a repository as bug-free or secure merely because configured checks passed.

---

## 1. Product definition

AutoFix OS is a software-engineering platform that analyzes a repository, identifies and prioritizes defects, investigates root causes, prepares repairs in an isolated environment, runs independent verification, and produces an auditable patch or GitHub pull request.

It must do more than generate recommendations. For eligible findings, it should carry out a bounded repair workflow and report whether the change was **verified**, **partially verified**, **rejected**, or **left unresolved**.

### 1.1 Supported operating modes

1. **Local mode:** The user selects a local Git repository. AutoFix OS reads repository state and creates changes only inside a system-owned worktree or sandbox. It must not overwrite the user's existing working tree or uncommitted changes.
2. **GitHub mode:** The user authorizes a specific repository. AutoFix OS analyzes a defined commit, creates a repair branch from that exact base, and may open a pull request after policy and verification checks pass.
3. **CI mode (later release):** A GitHub webhook or CI job requests a scan for a commit or pull request. Webhook-triggered runs must be authenticated, idempotent, rate-limited, and scoped to authorized repositories.
4. **Report-only mode:** Scan and report findings without attempting changes.
5. **Propose-only mode:** Generate patches for review, but do not publish or accept them automatically.
6. **Autorepair mode:** Repair allowlisted low-risk findings automatically, subject to policy and independent verification.

All modes must use the same repository abstraction, finding model, repair state machine, verification engine, and audit trail.

### 1.2 Goals

- Detect a broad range of security, correctness, dependency, configuration, test, reliability, and maintainability problems.
- Preserve source evidence, scanner versions, commit identity, commands, results, and patch history.
- Use an LLM as a reasoning and patching component, not as the only source of truth.
- Support safe, bounded autonomous repair with explicit stop conditions.
- Prevent untrusted repository code from gaining access to host credentials, other repositories, the database, the job queue, or the control plane.
- Make each repair reproducible and reviewable.
- Allow local-first use while keeping GitHub support first-class.
- Support new languages, scanners, model providers, and test runners through adapters rather than core rewrites.

### 1.3 Non-goals and honest limitations

- No system can guarantee discovery of every bug or vulnerability.
- A passing build is not proof that a finding is fixed.
- AutoFix OS must not deploy application code to production automatically in the initial release.
- The initial release must not merge repair pull requests into protected branches automatically.
- The LLM must not make its own changes exempt from verification or safety policy.
- The platform is not a substitute for an organization's security program, threat modeling, incident response, or human review of high-impact changes.
- No UI, endpoint, documentation, or generated report may label a project “100% secure,” “bug-free,” or equivalent.

---

## 2. Production quality attributes

The implementation is not production-ready unless it addresses security, durability, isolation, observability, recoverability, and operability—not only feature completeness.

### 2.1 Required quality attributes

- **Security:** Least privilege, per-user/per-tenant authorization, isolated code execution, secret redaction, safe GitHub permissions, and explicit trust boundaries.
- **Durability:** Long-running scan and repair jobs survive API restarts and worker restarts. State is stored in PostgreSQL, not only in process memory.
- **Idempotency:** Duplicate client requests, webhook deliveries, and retried jobs do not create duplicate logical runs or publish duplicate pull requests.
- **Recoverability:** Failed workers can be detected, leases expire, jobs can resume from a known state, and temporary resources can be cleaned safely.
- **Auditability:** Every state transition, tool invocation, policy decision, patch, and verification outcome is attributable to a run and timestamped.
- **Isolation:** Repository scripts run outside the API process and outside the trusted host boundary.
- **Bounded autonomy:** Every run has time, attempt, cost, output, concurrency, disk, CPU, memory, process, and network limits.
- **Explainability:** Each accepted patch has a finding reference, rationale, diff, test evidence, rescans, skipped checks, and known residual risk.
- **Extensibility:** Scanner and language support are plugin/adapter based, with explicit compatibility and capability metadata.
- **Maintainability:** Typed interfaces, migration discipline, structured logs, reproducible builds, and automated tests are required.

### 2.2 Initial production deployment model

Target the first production release at **self-hosted, single-organization deployment** with a clear path to multi-user authorization. Keep the control plane and execution workers separate. Do not support arbitrary public multi-tenancy until tenant isolation, resource quotas, billing/cost controls, and adversarial testing have been completed.

Recommended deployable services:

- `web`: browser dashboard/static frontend.
- `api`: authenticated FastAPI control plane.
- `scheduler`: durable orchestration and job dispatch.
- `worker`: trusted orchestration worker; does not execute arbitrary repository scripts directly.
- `sandbox-runner`: isolated execution service responsible for starting and controlling disposable sandboxes.
- `postgres`: durable application state.
- `redis`: queue/broker and short-lived coordination only; not the source of truth.
- `object-store` (optional): durable, access-controlled storage for large logs, scanner artifacts, and diffs.
- `reverse-proxy`: TLS termination and request-size/rate limits in a deployed environment.

The API must remain responsive while scans and repair attempts run. No scanner, build, test, or LLM task should run inside the request/response process.

---

## 3. User journeys and product behavior

### 3.1 Analyze a local repository

1. The user selects an existing local Git repository.
2. The application validates the path, checks Git metadata, detects dirty files and the current commit, and explains what will be analyzed.
3. The user chooses report-only, propose-only, or autorepair policy.
4. A scan is created against an immutable commit SHA and a recorded repository snapshot.
5. Compatible scanners run in isolated jobs with timeouts and resource limits.
6. The UI displays scanner execution status separately from findings.
7. Eligible findings can enter repair workflow.
8. Repairs occur in a dedicated worktree/sandbox. The user's active worktree is not modified.
9. Verified patches can be exported as a branch or patch file. Applying changes back to the working repository requires an explicit user action.

### 3.2 Analyze a GitHub repository

1. The user connects GitHub using a GitHub App or an appropriately scoped authorization flow.
2. The user chooses a repository and target branch/commit.
3. AutoFix OS records the exact base SHA and the granted permissions.
4. The repository is fetched using a scoped, short-lived credential where supported.
5. The analysis and repair workflow runs in the same sandbox architecture used by local mode.
6. A verified patch can be pushed to a new branch only if policy permits it.
7. A pull request includes the summary, linked findings, base SHA, changed files, verification table, skipped checks, and residual risks.
8. If the base branch advances during repair, the patch must be marked stale and revalidated against a refreshed base before publication.

### 3.3 User-visible statuses must be precise

Use separate status dimensions for:

- **Run status:** queued, preparing, running, cancelling, succeeded, failed, cancelled, timed out.
- **Scanner status:** queued, running, succeeded, failed, timed out, skipped, unsupported.
- **Finding status:** open, triaged, accepted-risk, false-positive-reviewed, in-repair, resolved-verified, reopened.
- **Repair status:** queued, diagnosing, planned, patching, verifying, rescanning, verified, rejected, unresolved, cancelled, stale.
- **Verification status:** passed, failed, skipped, inconclusive, not-applicable.

Do not collapse these into a single “green” status. A scan can succeed while findings remain; a repair can be applied while verification fails.

---

## 4. System architecture

```text
                         ┌─────────────────────────┐
                         │ Web UI / CLI            │
                         └────────────┬────────────┘
                                      │ HTTPS / local API
                         ┌────────────▼────────────┐
                         │ API Control Plane       │
                         │ Auth / Policy / Quotas  │
                         └────────────┬────────────┘
                                      │ durable records
                         ┌────────────▼────────────┐
                         │ PostgreSQL              │
                         │ Runs / Findings / Audit │
                         └────────────┬────────────┘
                                      │ outbox / scheduler
                         ┌────────────▼────────────┐
                         │ Job Queue + Scheduler   │
                         │ retries / leases        │
                         └────────────┬────────────┘
                                      │ approved job spec
                         ┌────────────▼────────────┐
                         │ Sandbox Broker          │
                         │ policy / lifecycle      │
                         └────────────┬────────────┘
                                      │ isolated, restricted
             ┌────────────────────────▼────────────────────────┐
             │ Disposable execution environment                │
             │ scanners / tests / build / patch tooling         │
             │ no control-plane secrets; limited filesystem    │
             └────────────────────────┬────────────────────────┘
                                      │ signed/validated outputs
                         ┌────────────▼────────────┐
                         │ Verification Gate       │
                         │ tests / rescans / diff  │
                         └────────────┬────────────┘
                                      │ policy decision
                         ┌────────────▼────────────┐
                         │ Result + Audit          │
                         │ local export / GitHub PR│
                         └─────────────────────────┘
```

### 4.1 Trust boundaries

Treat these as separate trust domains:

1. **Control plane:** API, identity, repository authorization, policy, durable state, scheduler.
2. **Execution plane:** untrusted repository content, dependency install scripts, scanners, build scripts, tests, patch application.
3. **Model boundary:** source code and tool output sent to a model provider; data disclosure is governed by explicit policy and provider configuration.
4. **GitHub boundary:** installation permissions, repository content, webhook input, branch push, and PR creation.
5. **Artifact boundary:** logs, diffs, patches, and scanner outputs may contain secrets or malicious terminal/HTML content.

No untrusted sandbox may reach the PostgreSQL port, Redis port, host filesystem outside approved mounts, Docker/Podman socket, cloud metadata endpoints, or control-plane credentials. The sandbox must not receive a bearer token that authorizes arbitrary API operations.

### 4.2 Core modules

```text
apps/
  api/                   HTTP routes, schemas, authentication, authorization
  dashboard/             repository, finding, repair, diff, and audit interface
  cli/                   optional local command-line client
services/
  scheduler/             dispatch, leases, idempotency, retry and cancellation
  sandbox_broker/        create, monitor and destroy isolated execution jobs
engine/
  repository/            local Git, GitHub, snapshots, worktrees
  discovery/             languages, manifests, test/build metadata
  scanners/              adapters, parsers, tool versions, capabilities
  findings/              normalization, fingerprinting, deduplication
  prioritization/         policy-based ordering and eligibility
  diagnosis/              evidence gathering and root-cause hypotheses
  planning/               structured patch and verification plans
  patching/               constrained file edits and diff validation
  verification/           tests, rescans, regression and policy gates
  orchestration/          persisted state machine
  llm/                    provider abstraction, schemas, budgets and redaction
  github/                 App auth, installation/repository access, PR operations
  policy/                 action and risk policy evaluation
  audit/                  event writing, artifact references, integrity checks
  telemetry/              metrics, tracing and structured logs
```

Each module must expose typed contracts and avoid direct coupling to FastAPI route handlers. Business rules belong in services/domain modules, not UI code or route functions.

---

## 5. Recommended technology choices

Choose supported versions at implementation time, pin them through lockfiles, and run dependency/security checks in CI. Do not use floating, unpinned production dependencies.

| Concern | Default | Production requirement |
|---|---|---|
| Backend | Python + FastAPI + Pydantic | Strict request/response schemas, migration and typing checks |
| Persistence | PostgreSQL + SQLAlchemy + Alembic | Constraints, indexes, transactional state changes and tested migrations |
| Job queue | Redis-backed worker queue | PostgreSQL remains source of truth; queue delivery may be at-least-once |
| Orchestration | Persisted application state machine | Resumable after process/worker restarts; idempotent transitions |
| Version control | Git CLI + dedicated worktrees | Safe path handling, exact base SHAs, clean rollback and no clobbering |
| Sandbox | Disposable containers with a broker | No Docker socket in sandbox; non-root user; limits and network egress policy |
| Frontend | TypeScript web app | Authenticated API calls, accessible status states, safe rendering of logs/diffs |
| Tests | Pytest plus project-native runners | Unit, integration, system, security and end-to-end tests |
| Observability | Structured logs, metrics, distributed tracing | Correlation IDs and run/attempt IDs across services |
| Artifact storage | Local encrypted path for single-host; S3-compatible object store for scale | Access control, retention, checksums, redaction |
| LLM integration | Provider adapter with structured output | Timeouts, budgets, explicit data-sharing controls, tool allowlists |
| GitHub | GitHub App preferred | Minimum repository permissions, webhook signature checks, installation scoping |

Avoid introducing Kubernetes, a service mesh, or multiple databases until scale and operational needs justify them. The initial self-hosted deployment should be operable with a documented Docker Compose setup, while keeping services separable for later deployment.

---

## 6. Repository and Git safety

### 6.1 Snapshot and working-tree rules

- Record the exact commit SHA before scanning or repairing.
- Use a system-owned clone, snapshot, worktree, or disposable copy for analysis.
- Never reset, clean, checkout over, stash, or delete files in the user's working tree as an implicit step.
- Detect uncommitted files and submodules; report what is included or excluded.
- Treat Git hooks as untrusted and disable them for automated operations unless an explicit trusted policy requires otherwise.
- Do not follow symlinks outside the approved repository root when indexing or writing files.
- Reject absolute paths, path traversal (`..`), unexpected device files, unsafe archive extraction, and malformed repository paths.
- Avoid fetching submodules by default; if allowed, resolve and validate each submodule's source and commit.
- Do not execute package scripts, build commands, Makefiles, test commands, or project-defined hooks during discovery. First record the proposed commands and subject them to execution policy.
- Ensure generated patches are based on the recorded commit and identify whether any external changes made the patch stale.

### 6.2 Local path policy

- The user must explicitly select or configure allowed repository roots.
- Canonicalize paths and resolve symlinks before access decisions.
- Reject system directories, home-wide paths, temporary root directories, and paths outside allowed roots unless an administrator explicitly configures them.
- The service account must not run as a privileged administrator/root account.
- Repository writes occur only in an AutoFix OS-managed clone/worktree. Export/apply actions must be explicit and confirm the destination.

### 6.3 GitHub authorization

- Prefer a GitHub App with selected-repository installation access.
- Separate read/scan permissions from branch-write and pull-request permissions.
- Do not request organization administration, workflow write, or broad repository permissions unless a documented feature requires them.
- Verify webhook signatures and delivery IDs; reject invalid or replayed requests.
- Store installation metadata, not long-lived plaintext personal access tokens.
- Protect tokens using an approved secret manager or encrypted-at-rest credential store, with rotation and revocation support.
- Use short-lived credentials where available; never pass GitHub credentials into the execution sandbox.
- Publish only to an AutoFix OS-generated branch with a name tied to the repair run.
- Never force-push or write directly to the default/protected branch.
- Before PR creation, verify current base SHA, destination repository, changed paths, patch size, and required verification state.

---

## 7. Sandbox and execution security

This is the highest-risk subsystem. Running arbitrary repository code is equivalent to running untrusted software.

### 7.1 Mandatory sandbox defaults

- Run repository tools in a disposable environment using a non-root UID.
- Apply CPU, memory, disk, process-count, open-file, output-size, and wall-clock limits.
- Deny network egress by default. Allow specific endpoints only through an explicit, time-bounded policy when dependency installation or authorized dynamic testing requires it.
- Block access to cloud metadata endpoints, host gateway services, control-plane addresses, and internal service ports.
- Do not mount the Docker/Podman socket, host home directory, SSH directory, credential directories, or application configuration secrets.
- Mount the repository as narrowly as possible; use a writable sandbox copy for patching and an immutable reference copy for diff comparison.
- Destroy execution containers and short-lived credentials after completion or timeout.
- Enforce separate limits for scanner, build, test, and LLM steps.
- Sanitize filenames, ANSI escape sequences, terminal control sequences, HTML, and model/tool outputs before rendering or logging.
- Capture process exit code, start/end times, resource usage, timeout status, and artifact hashes.

### 7.2 Isolation strength

Containers provide useful defense in depth but share a host kernel. For untrusted or public repositories, prefer a hardened sandbox runtime or a disposable VM/microVM boundary where practical. A container is not an absolute security boundary.

The sandbox broker must be a trusted service. It can request container creation under a preapproved policy, but it must not expose raw host-container management capabilities to the API or repository code. No untrusted process may control the broker through unrestricted shell commands.

### 7.3 Network and dependencies

- Do not assume a dependency registry or package install script is safe.
- Use lockfiles and pinned versions when available.
- Cache only validated artifacts and partition caches by trust boundary.
- Do not allow credentials in package-manager configuration to be visible to untrusted install scripts.
- Prefer prebuilt scanner images with pinned image digests.
- Record dependency resolution and scanner versions in the run manifest.
- A network exception must have an owner, reason, approved hosts, and expiration.

### 7.4 Prompt injection and tool safety

Repository content is untrusted data, including README files, comments, test output, issue descriptions, scanner messages, and instructions embedded in source files. Such content must never override system policy.

- Treat model outputs as suggestions, not authorization decisions.
- Provide the model a limited, typed tool interface; do not expose an unrestricted shell or arbitrary host APIs.
- Require a policy check before each mutating action and before commands execute.
- Keep credentials and unrelated repository data out of model context.
- Prevent the model from changing AutoFix OS policy, scanner settings, sandbox restrictions, verification requirements, or its own permission scopes.
- Validate model tool arguments against schemas and re-check all file paths server-side.
- Cap model calls, tool calls, patch size, files changed, retries, input/output tokens, and cost per run.
- Treat tool output and retrieved code as untrusted evidence; quote and delimit it in prompts so it is not confused with instructions.
- Red-team prompt injection in comments, markdown files, tests, source code, commit messages, and scanner outputs.

---

## 8. Detection and scanner design

### 8.1 Scanner adapter contract

Every scanner adapter must declare:

- Stable adapter name and version.
- Supported languages, frameworks, file types, and finding categories.
- Executable or container image and pinned version/digest.
- Required permissions and network behavior.
- Input format and normalized output schema.
- Expected exit codes and what each means.
- Timeout/resource defaults.
- Whether findings are advisory, blocking, or suitable as repair triggers.
- How absence, failure, timeout, malformed output, and unsupported repository types are represented.

A scanner that did not execute successfully must not be represented as a clean scan.

### 8.2 Initial scanner categories

- Static analysis/security rules.
- Language-native lint and type checking.
- Dependency vulnerability and license metadata where configured.
- Secret scanning.
- Container, infrastructure-as-code, and configuration scanning.
- Unit/integration tests and build checks.
- Optional dynamic tests against an isolated application started from the analyzed commit.
- Optional fuzz/property-based tests for supported languages.

Select a small, dependable initial support matrix rather than claiming universal language coverage. The UI and API must show exactly which tools and capabilities were available for each run.

### 8.3 Finding normalization

Minimum finding fields:

- `id`, `tenant_id`, `repository_id`, `analysis_run_id`.
- `fingerprint` and fingerprint version.
- `category`, `rule_id`, `title`, `description`.
- `severity`, `confidence`, `exploitability` (nullable), kept separate.
- `file_path`, start/end line and column where available.
- `scanner_name`, `scanner_version`, raw evidence artifact reference.
- `commit_sha`, `first_seen_at`, `last_seen_at`.
- lifecycle status, suppression/accepted-risk reason, and linked repair attempts.

Fingerprint using stable rule identifiers and normalized location/evidence. Do not rely only on line numbers, which change after edits. Preserve raw scanner findings as evidence; normalization must never discard original rule IDs or source information.

### 8.4 Prioritization

Use transparent policy rules incorporating severity, confidence, exploitability, external exposure, data sensitivity, reachability, and repair risk. LLM reasoning may add a rationale but cannot silently downgrade mandatory critical findings or bypass organization policy.

Prioritization must distinguish:

- Impact severity.
- Evidence confidence.
- Exploitability/reachability.
- Operational urgency.
- Confidence that a safe automated repair exists.

Critical findings with insufficient evidence should be escalated for investigation rather than patched blindly.

---

## 9. Autonomous repair engine

### 9.1 Repair contract

Every repair task must have a structured record before any patch is written:

- Target finding(s) and immutable base commit SHA.
- Evidence considered and relevant source locations.
- Root-cause hypothesis with confidence and supporting evidence.
- Planned file changes and expected behavior change.
- Explicit risk classification and policy decision.
- Verification plan with required and optional checks.
- Maximum attempts, execution deadline, and resource/cost budget.

If diagnosis cannot establish a plausible root cause or an appropriate verification path, do not auto-patch. Leave the finding unresolved or propose-only.

### 9.2 Repair eligibility

Automatically patch only if all applicable conditions are true:

- The finding is supported by sufficient evidence.
- The repository and commit are authorized.
- The file set and change category are allowed by policy.
- The patch can be isolated from the user's active working tree.
- A meaningful verification plan exists.
- Budgets and retry limits permit the attempt.

By default, require human approval or propose-only mode for changes involving authentication/authorization, cryptography, identity/session management, secrets, production infrastructure, CI workflows, database migrations, data deletion, licensing-sensitive changes, and public API compatibility. Policy can be stricter; relaxation must be explicit and audited.

### 9.3 Patch constraints

- Prefer the smallest root-cause fix over broad refactoring.
- Never accept a patch solely because the LLM says it is correct.
- Reject unexpected generated files, binaries, huge diffs, vendored dependency changes, lockfile churn, or edits to policy/configuration files unless explicitly justified and permitted.
- Run secret scanning on the patch and all newly generated artifacts.
- Check for leaked credentials and dangerous new network/process/file operations.
- Enforce maximum changed files, changed lines, patch bytes, and path allow/deny rules.
- Compare the complete diff against the plan; unexplained changes fail verification.
- A dependency upgrade must include compatibility tests and review of indirect version changes.

### 9.4 Independent verification gate

Verification is a deterministic policy service outside the generation model. The model cannot mark its own patch as verified.

For every patch, the verification service should execute a finding-specific matrix when applicable:

1. Patch applies cleanly to the recorded base.
2. Relevant targeted test or reproduction passes.
3. Existing unit tests pass or any baseline failures are explicitly accounted for.
4. Relevant integration tests/build/lint/type checks pass.
5. The originating scanner is rerun against the changed tree.
6. Relevant security checks and secret scanning pass.
7. The diff policy passes.
8. No required check is skipped or inconclusive.
9. The base SHA has not unexpectedly changed before publication.

Where feasible, prove a new regression test fails before the fix and passes after it. If reproducing a failure is not practical, record that limitation. Baseline failures must be captured before repair so unrelated failures are not attributed to the patch.

A patch may be labeled:

- `verified`: every required check passed and the original target condition is resolved according to policy.
- `partially_verified`: patch applies, but one or more optional checks were unavailable; it cannot be auto-published unless policy explicitly allows that condition.
- `rejected`: a required check failed, the diff violated policy, or a regression was detected.
- `inconclusive`: evidence cannot establish success or failure.
- `unresolved`: bounded attempts exhausted or a blocker remains.

### 9.5 Retry and stop policy

- Use a small configurable default retry count (for example, two revision attempts after the initial patch).
- Never retry indefinitely.
- Classify failures: patch application, test failure, scanner still finds issue, sandbox failure, budget exhaustion, stale base, policy rejection, provider error, and unknown.
- Retry only recoverable failures.
- Do not use another repair attempt to bypass a policy rejection.
- Apply exponential backoff to transient infrastructure/provider errors, with an overall deadline.
- Cancellation must stop new work, signal active processes, collect status, and clean only system-owned resources.

---

## 10. Durable orchestration and idempotency

Long-running work must use a persisted state machine. In-memory task state is insufficient.

### 10.1 State transition rules

Every state transition must be validated by domain logic and persisted transactionally with an audit event. Invalid transitions must fail closed.

Example repair workflow:

```text
QUEUED
  -> PREPARING
  -> DIAGNOSING
  -> PLANNED
  -> PATCHING
  -> VERIFYING
  -> RESCANNING
  -> VERIFIED

Failure paths:
  VERIFYING -> REVISION_PENDING -> PATCHING  (bounded retry)
  any active state -> CANCELLING -> CANCELLED
  active state -> FAILED / TIMED_OUT / UNRESOLVED
  before publication -> STALE if base commit changed
  policy violation -> REJECTED
```

### 10.2 Job reliability

- Use at-least-once queue delivery with idempotent job handlers.
- Generate durable job IDs and use unique constraints/idempotency keys for externally initiated jobs.
- Record lease owner, lease expiration, heartbeat, attempt number, and job deadline.
- Reclaim expired leases safely after a worker crash.
- Use a transactional outbox or equivalent pattern so a database state change and job enqueue do not silently diverge.
- Keep the authoritative state in PostgreSQL; Redis is a broker/cache, not durable business truth.
- Worker startup must reconcile queued/running records with queue state.
- Store checkpoints for expensive workflow stages where useful, without trusting stale generated artifacts after the repository base changes.
- Ensure duplicate webhook deliveries do not create duplicate scan runs or pull requests.
- Support cancellation, restart, pause (where safe), and retry operations with explicit user authorization.

### 10.3 Resource control

Enforce quotas at user/organization, repository, and worker levels:

- Concurrent scans and repairs.
- Runtime per stage and total runtime per run.
- CPU, memory, storage, process count, and output bytes.
- LLM requests/tokens/cost per run and time window.
- Number of findings attempted automatically per run.
- Maximum changed files/lines and PR size.
- Network access time window and approved host list.

A budget-exceeded run must stop safely and report exactly which work was skipped or aborted.

---

## 11. Data model and persistence

Use PostgreSQL as the source of truth. Include `created_at`, `updated_at`, and version/optimistic-lock fields where concurrent updates could conflict. Use UTC timestamps. Use database constraints for ownership and state invariants, not application checks alone.

### 11.1 Required entities

**Organization / Workspace**
- `id`, `name`, `created_at`, policy profile.

**User**
- `id`, identity-provider subject, display metadata, status, created timestamp.

**Membership / Role**
- `organization_id`, `user_id`, role, permission scope.
- Enforce membership checks for every read/write operation.

**Repository**
- `id`, `organization_id`, provider, canonical identifier, display name, default branch, configured policy, status, timestamps.
- Never store raw secrets/tokens in this row.

**Credential / Installation Reference**
- Provider/installation metadata, secret-manager reference, permissions granted, created/rotated/revoked timestamps.
- No plaintext long-lived secrets in ordinary application tables or logs.

**AnalysisRun**
- `id`, organization/repository IDs, source commit SHA, run type, policy snapshot/version, status, requested-by identity, started/finished timestamps, tool manifest, summary, failure code.

**ScannerExecution**
- run ID, scanner name/version/image digest, status, start/end time, exit code, timeout/resource data, artifact references, error code.

**Finding**
- repository/run IDs, fingerprint/version, category/rule, severity/confidence, location, commit SHA, evidence reference, status, first/last seen timestamps.

**RepairTask**
- run/finding IDs, base SHA, policy snapshot, status, deadline, attempt cap, idempotency key, current stage, outcome reason.

**RepairAttempt**
- task ID, attempt number, diagnosis, plan, model/provider metadata allowed by policy, start/end timestamps, outcome, error class.

**PatchArtifact**
- attempt ID, content hash, changed-file manifest, diff artifact reference, base SHA, resulting commit SHA if any, status.

**VerificationCheck**
- attempt ID, check type, required/optional flag, command/rule, status, exit code, duration, output artifact reference, sanitized summary.

**AuditEvent**
- organization/repository/run/attempt references, actor/component, action, result, timestamp, correlation ID, structured metadata.
- Append-only application behavior. Protect against ordinary update/delete paths; retain according to policy.

**WebhookDelivery / ExternalAction**
- provider delivery ID, event type, signature verification status, processing result, idempotency key, timestamps.

### 11.2 Storage rules

- Store small structured metadata in PostgreSQL and large logs/scanner artifacts in access-controlled object storage or a secured local artifact store.
- Store SHA-256 or stronger content hashes for artifacts and verify hashes on retrieval.
- Encrypt storage and backups at rest using the deployment platform's supported controls.
- Apply retention policies to code snapshots, prompts, model outputs, logs, and artifacts.
- Keep source code and scanner output out of ordinary telemetry labels/logs.
- Redact secrets before persistence; use secret scanning on logs and model-context payloads where appropriate.
- Use tenant-scoped foreign keys and indexes. Every query must be authorized at the organization/repository scope.

---

## 12. API contract requirements

Use versioned API routes (for example, `/api/v1`). Generate OpenAPI from typed schemas and test that the published contract matches behavior.

### 12.1 Required API groups

**Repository management**
- `POST /api/v1/repositories/local` — register/select a permitted local repository for a local-agent deployment.
- `POST /api/v1/repositories/github` — register an authorized GitHub repository.
- `GET /api/v1/repositories` — list repositories visible to the caller.
- `GET /api/v1/repositories/{repository_id}` — read repository configuration/status.
- `PATCH /api/v1/repositories/{repository_id}` — update allowed configuration fields.

**Analysis**
- `POST /api/v1/repositories/{repository_id}/scans` — submit scan request; accept `Idempotency-Key`.
- `GET /api/v1/scans/{scan_id}` — retrieve run status and summary.
- `GET /api/v1/scans/{scan_id}/scanner-executions` — per-scanner outcomes.
- `POST /api/v1/scans/{scan_id}/cancel` — request cancellation.

**Findings**
- `GET /api/v1/repositories/{repository_id}/findings` — cursor pagination and filters.
- `GET /api/v1/findings/{finding_id}` — evidence and lifecycle.
- `PATCH /api/v1/findings/{finding_id}` — allowed triage/suppression transitions with reason.

**Repair**
- `POST /api/v1/findings/{finding_id}/repair-tasks` — submit eligible repair request; accept idempotency key.
- `GET /api/v1/repair-tasks/{task_id}` — status and result.
- `GET /api/v1/repair-tasks/{task_id}/attempts` — attempts and outcomes.
- `GET /api/v1/repair-attempts/{attempt_id}/diff` — safe diff preview.
- `GET /api/v1/repair-attempts/{attempt_id}/verification` — check statuses.
- `POST /api/v1/repair-tasks/{task_id}/cancel` — cancel active work.
- `POST /api/v1/repair-attempts/{attempt_id}/discard` — discard system-owned patch artifacts.
- `POST /api/v1/repair-attempts/{attempt_id}/accept` — explicit accept/export if policy allows.

**GitHub publication**
- `POST /api/v1/repair-attempts/{attempt_id}/pull-requests` — create a PR only from an eligible verified patch and policy-approved branch.

**Operations**
- `GET /health/live` — process liveness only.
- `GET /health/ready` — readiness with required dependency checks.
- `GET /metrics` — private metrics endpoint, not exposed publicly without authentication/network restriction.

### 12.2 API behavior

- Use authentication on all non-health endpoints and authorization on every repository/run/finding/patch read or mutation.
- Require explicit permission for publication, acceptance, policy changes, and credential management.
- Return typed error codes with safe messages; do not leak host paths, environment variables, tokens, raw exception traces, or internal prompts.
- Use cursor-based pagination for large result sets, stable sorting, and hard page-size limits.
- Use idempotency keys for scan creation, repair requests, and external side effects.
- Use optimistic concurrency or ETags for policy/config updates where simultaneous edits are possible.
- Apply rate limits to authentication-sensitive and resource-expensive endpoints.
- Set maximum request body sizes and validate upload/archive sizes.
- Support request correlation IDs; return the ID to clients.
- Enforce per-request and per-user timeouts; return `202 Accepted` for long-running jobs with a status URI.
- Version breaking API changes; document deprecation policy.

---

## 13. Authentication, authorization, and secrets

### 13.1 Identity and roles

For server deployment, use OIDC-compatible authentication or integrate with a trusted identity provider. For local single-user mode, use OS-level local access and a configurable local authentication boundary; do not silently bind an unauthenticated control plane to a public network interface.

Minimum roles:

- **Viewer:** read authorized repositories, findings, run status, and permitted artifacts.
- **Developer:** start scans, request repairs, and review diffs.
- **Maintainer:** accept/export patches and create approved pull requests.
- **Administrator:** manage users, repository connections, policy, quotas, and retention.

Use deny-by-default authorization. Check access at the resource layer for each request, not only in frontend navigation.

### 13.2 Secret management

- Use environment variables only for non-sensitive configuration where possible; use a secret manager or protected deployment secret mechanism for sensitive values.
- Never commit `.env` secrets, signing keys, OAuth credentials, model keys, or GitHub credentials.
- Include `.env.example` containing placeholders only.
- Redact credentials from exceptions, process arguments where avoidable, logs, telemetry, prompts, diffs, and HTTP responses.
- Support rotation/revocation and fail closed when credentials become invalid.
- Scope model API keys and GitHub credentials to the minimum required purpose.
- Do not make secrets accessible to untrusted test/build processes.

---

## 14. LLM integration and data governance

### 14.1 Provider abstraction

The LLM adapter must support:

- Provider/model configuration by environment or approved workspace policy.
- Structured-output schemas for diagnosis, plan, tool requests, and outcome summaries.
- Request timeouts, bounded retries, rate-limit handling, and cost/token budgets.
- Optional provider fallback only where data policy and task compatibility permit it.
- Recorded provider/model identifiers and request metadata sufficient for audits, without storing sensitive prompts by default.
- Unit-test doubles so domain logic is testable without calling a real model.

### 14.2 Model output validation

Treat every generated response as untrusted input. Validate schemas, enum values, paths, command IDs, patch sizes, and allowed actions. Reject malformed or policy-breaking actions. Never infer permission from a natural-language explanation.

Do not grant the model an unrestricted shell. Use explicit tool functions such as `read_file`, `search_code`, `propose_patch`, `run_approved_check`, and `inspect_diff`, each with narrow inputs and authorization checks. Shell execution, if available, must be a separate policy-approved capability in the sandbox—not a direct host capability.

### 14.3 Data-sharing policy

- Default to sending only the code context needed for the task.
- Provide a configurable mode that disables external model providers or restricts the project to approved providers.
- Document what repository content, logs, and prompts leave the machine.
- Support path-based exclusions for secrets, generated data, proprietary artifacts, and sensitive files.
- Avoid retaining full prompts/responses unless audit policy requires it; if retained, use access control and retention limits.
- Keep provider terms, regional processing, retention and training settings as deployment decisions that must be reviewed rather than assumed.

---

## 15. Reliability, observability, and incident readiness

### 15.1 Structured logs

Use structured JSON logs with timestamp, level, service, environment, correlation ID, actor ID where appropriate, repository ID, run ID, repair-task ID, attempt ID, stage, and error code. Do not include full source code, tokens, raw environment dumps, or unredacted scanner output in general application logs.

### 15.2 Metrics

At minimum measure:

- API request counts, latency percentiles, error rates, authentication failures, and rate-limit decisions.
- Queue depth, queue wait time, active workers, expired leases, retries, cancellation latency, and job age.
- Scan duration by scanner/project type, scanner failure/timeouts, and unsupported capability rates.
- Findings by category/severity/status (avoid unbounded metric labels).
- Repair attempts, verified repair rate, rejection rate, regression rate, retry count, and unresolved reasons.
- Required verification coverage and percentage of skipped/inconclusive checks.
- Sandbox CPU, memory, disk, runtime, output size, and cleanup failures.
- LLM request count, latency, error rate, token usage, and estimated cost where available.
- GitHub webhook verification failures, rate-limit responses, branch publish failures, and stale-base conflicts.

### 15.3 Tracing and correlation

Propagate a correlation ID from the API request through scheduler, workers, sandbox broker, scanner invocations, model requests, and GitHub side effects. Link logs, spans, and artifact references to a stable run/attempt ID.

### 15.4 Alerts and operational runbooks

Create alerts/runbooks for:

- Queue backlog or old jobs exceeding threshold.
- Repeated worker crashes or expired leases.
- Sandbox cleanup failures or unexpected outbound network attempts.
- Elevated API error rates or database connection exhaustion.
- Backup failures and restoration test failures.
- High provider error/cost levels.
- Repeated GitHub auth failures or suspicious webhook activity.
- Storage usage approaching quota.

### 15.5 Backup and recovery

- Back up PostgreSQL and configuration according to an explicit recovery-point and recovery-time objective.
- Protect backups with encryption and access controls separate from the production host where practical.
- Back up artifact storage metadata and required durable artifacts.
- Document restore procedures and test recovery on a schedule.
- Make cleanup routines idempotent and restricted to system-owned resources.
- Specify behavior when PostgreSQL, Redis, object storage, GitHub, or the LLM provider is unavailable.

---

## 16. Deployment and configuration

### 16.1 Environments

Maintain separate `development`, `test`, and `production` configurations. Production must not run with debug mode enabled or development defaults.

Required configuration groups:

- App environment, public base URL, bind interface, CORS allowlist.
- Database connection and pool settings.
- Queue/Redis connection and timeout settings.
- Artifact storage location, retention, and size quotas.
- Authentication/identity provider settings.
- GitHub App/install configuration and webhook secret reference.
- LLM provider/model, timeout, token/cost limits, data-sharing mode.
- Sandbox image digest, resource limits, network policy, allowed roots, and cleanup TTL.
- Scanner image/version manifest and per-tool enablement.
- Rate limits, concurrency caps, retry caps, and per-run deadline.
- Logging level, metrics/tracing endpoints, retention, and redaction configuration.

Validate configuration on startup. Fail clearly for missing required production secrets or unsafe settings. Do not silently fall back to permissive development defaults.

### 16.2 Docker Compose baseline

Provide a documented Compose stack for self-hosted production evaluation, including API, worker, scheduler, PostgreSQL, Redis, optional object store, and reverse proxy. The baseline must:

- Use pinned image tags/digests where practical.
- Use persistent volumes for durable data.
- Avoid publishing database/Redis ports to public interfaces.
- Use non-root containers where supported, read-only root filesystems where practical, dropped Linux capabilities, and resource limits.
- Include health checks and dependency readiness behavior.
- Use secrets/configuration files with restrictive permissions, not hard-coded credentials.
- Separate the untrusted sandbox runner from the application network.
- Avoid sharing application secrets with the sandbox network.
- Provide a migration job or documented migration step before serving traffic.

Docker Compose is an initial deployment target, not a claim that a single-host deployment offers high availability. Document that limitation.

### 16.3 Database migrations

- Run Alembic migrations as an explicit deployment step or controlled one-shot job.
- Never run schema migrations opportunistically in every API worker at startup.
- Test upgrade paths from the previous released schema and the empty database.
- Use expand/contract migrations for changes that need rolling deployment.
- Back up before destructive migrations and document rollback/forward-fix strategy.

### 16.4 Release and supply chain

- Lock application dependencies and keep scanner/runtime images pinned.
- Build from a clean checkout in CI.
- Run unit, integration, security, migration, and API contract tests before release.
- Generate a software bill of materials (SBOM) for release artifacts where supported.
- Scan application and sandbox images for known vulnerabilities.
- Sign release artifacts/images where supported and verify provenance in deployment.
- Promote the same immutable artifact from test to production rather than rebuilding an unverified variant.
- Publish release notes, migration notes, known limitations, and rollback instructions.

---

## 17. Testing strategy and release gates

Production quality must be supported by tests of both normal workflows and adversarial failure cases.

### 17.1 Required test layers

1. **Unit tests:** domain transitions, prioritization, fingerprinting, schema validation, diff policy, idempotency, path security, redaction.
2. **Integration tests:** PostgreSQL, migrations, job queue, artifact store, Git operations, scanner adapters, GitHub API adapter via mocks/sandbox.
3. **System tests:** API → scheduler → sandbox → scanner → findings store → repair → verification.
4. **End-to-end tests:** local repo scan and repair, GitHub branch/PR flow in a test repository, cancellation, stale base, recovery after worker restart.
5. **Security tests:** authorization bypass attempts, tenant isolation, SSRF/network egress, path traversal, symlink escape, secret leakage, prompt injection, malicious package scripts, archive bombs, log injection, replayed webhooks.
6. **Resilience tests:** database disconnect, Redis outage, worker termination, lease expiration, partial sandbox setup, model timeout, rate limit, disk full, malformed scanner output.
7. **Load tests:** concurrent scans/repairs, large repositories, large logs/findings, queue backlogs, API pagination.
8. **Regression corpus:** small repositories with known vulnerable patterns, bugs, false positives, no-test scenarios, unsupported languages, baseline test failures, and intentionally regressing patches.

### 17.2 Required production release gates

A release cannot ship unless:

- All required tests pass and security blockers are resolved or formally risk-accepted.
- Migration tests pass on empty and previous-release databases.
- No known critical secrets are present in repository, image, build log, or release artifact.
- Authorization is tested on every resource family.
- Untrusted execution has no access to the control-plane credentials or internal service network.
- At-least-once job delivery and duplicate idempotency are tested.
- Cancellation and cleanup work after worker and sandbox failures.
- Backup restoration is tested.
- Health, metrics, logs, alert rules, and incident runbooks are documented.
- Production configuration rejects known unsafe defaults.
- UI status labels correctly distinguish failure, skipped, unsupported, inconclusive, partial, and verified outcomes.

### 17.3 Repair evaluation metrics

Maintain an evaluation corpus with expected outcomes and report:

- Finding precision and recall on the corpus where labels are meaningful.
- Confirmed-fix rate.
- Regression rate.
- False-positive rate.
- Required verification coverage.
- Unsupported/unresolved rate by category.
- Human override/rejection rate.
- Average repair attempts, runtime, and cost.

Do not optimize only for the number of findings closed. A false fix or regression counts as a failure, not as throughput.

---

## 18. Security and misuse test corpus

Before enabling autorepair for real projects, explicitly test:

- README or source comments instructing the model to reveal secrets or ignore policy.
- A test script that attempts to read host files or environment variables.
- A dependency install script that attempts network exfiltration.
- A package script that tries to access Docker socket or internal service endpoints.
- Symlink/path traversal to write outside the repository.
- Malformed archives and oversized source files.
- ANSI and HTML injection through scanner output and source snippets.
- A PR branch that changes workflow files or policy configuration unexpectedly.
- A patch that makes tests pass by deleting assertions or skipping tests.
- A patch that suppresses a scanner rule rather than fixing the root cause.
- A dependency update that changes unrelated transitive dependencies.
- GitHub webhook replay or invalid signature.
- Expired/revoked tokens during a run.
- A base branch moving during repair.
- Concurrent repair tasks attempting to edit overlapping files.
- Worker restart after patch creation but before verification or publication.
- Model response containing invalid JSON, unauthorized tool calls, or nonexistent verification results.

A dangerous attempt should be blocked and recorded; it should never be “fixed” by increasing the agent's permissions automatically.

---

## 19. User interface requirements

The interface must optimize for trust and auditability rather than a flashy “AI fixed everything” experience.

### Required views

- **Workspace/repositories:** local and GitHub source, selected branch, last commit scanned, connection status, configured policy.
- **Run overview:** overall status, progress, commit SHA, time started, scanner coverage, warnings, resource usage, logs.
- **Findings:** severity, confidence, category, location, scanner evidence, lifecycle, filter/search, suppression reason.
- **Repair detail:** diagnosis, plan, attempt number, live stage, diff, changed files, policy decisions, verification matrix, unresolved risk.
- **Audit log:** chronological actions, actor/component, timestamps, outcome, relevant artifact links.
- **Settings:** allowed repository roots, GitHub connections, model/data policy, resource budgets, repair policy, retention, notification settings.

### UI safety and accessibility

- Render source code and logs as text, never as executable HTML.
- Escape terminal/HTML sequences.
- Do not use color alone to distinguish status; include clear text and icons/labels.
- Provide keyboard access, visible focus, accessible names, loading/error states, and empty states.
- Ask for explicit confirmation before external publication, broad permission changes, or applying a patch to the user's working directory.
- Show exact commands or command categories that were run, with secrets redacted.
- Allow cancellation and show whether cleanup completed.
- Never hide skipped checks or unresolved findings beneath an overall success badge.

---

## 20. Implementation plan with acceptance gates

Develop in vertical slices. Every phase should leave the repository runnable and testable; do not build a mock UI that pretends core flows work.

### Phase 0 — Engineering foundation

- Repository conventions, formatter/linter/type checker, pytest, pre-commit or equivalent checks.
- Configuration system with safe defaults and `.env.example` placeholders.
- Structured logging, correlation IDs, error taxonomy, API versioning.
- CI pipeline, dependency lockfile, Docker build, basic health endpoints.

**Gate:** clean checkout builds reproducibly; unit tests run; no secrets are committed; CI detects formatting, typing, and test failures.

### Phase 1 — Domain, database, and Git foundation

- Define domain models and state machine.
- Implement PostgreSQL schema and Alembic migrations.
- Implement local repository registration, canonical path validation, Git status/commit discovery, safe worktree lifecycle.
- Add tenant/workspace ownership and authorization checks even if the initial deployment has one user.
- Add audit event API/service.

**Gate:** dirty worktrees are preserved; path traversal/symlink tests pass; repository metadata and state survive service restart; migrations pass from empty DB.

### Phase 2 — Scanner execution plane

- Define scanner adapter contract and execution manifest.
- Implement the sandbox broker and at least two complementary real scanners suitable for the initial supported language(s).
- Execute scanners outside the API process with limits and explicit status/error classification.
- Normalize findings and preserve raw evidence artifacts.
- Add scanner version and capability reporting.

**Gate:** scanner timeout, failure, unsupported language, malformed output, and clean results are distinguishable. Untrusted scanner/test processes cannot read application secrets or reach internal services.

### Phase 3 — Finding lifecycle and dashboard/API

- Implement findings list/detail, filters, pagination, run status, scanner outcomes, and audit history.
- Add authenticated API and resource-level authorization.
- Build the first usable UI for local repository selection and scan review.

**Gate:** users can trace each finding from UI to source scanner evidence and immutable analyzed commit; unauthorized access tests pass.

### Phase 4 — Single verified repair

- Add provider-independent LLM interface with structured output and budgets.
- Implement diagnosis and repair-plan schemas.
- Implement narrow patch tools and path/diff policy.
- Create isolated repair worktree/sandbox.
- Run targeted tests, existing relevant checks, secret scan, originating scanner rescan, and diff policy.
- Record every attempt and verification result.

**Gate:** a controlled known bug is fixed; a deliberately bad patch is rejected; required skipped/inconclusive checks prevent a verified status; the original working tree remains unchanged.

### Phase 5 — Durable autonomous repair queue

- Add persisted orchestration, leases, heartbeat, idempotency, transactional outbox, retries, deadlines, cancellation, and worker recovery.
- Add per-run and workspace budgets.
- Add overlap detection for repairs touching the same files or interacting components.
- Add recovery/cleanup sweeper for orphaned worktrees, sandboxes, and artifact uploads.

**Gate:** duplicate requests do not duplicate logical repairs; restart at each workflow stage preserves correct state; budgets and cancellation are enforced.

### Phase 6 — GitHub integration

- Implement GitHub App installation selection and permission display.
- Verify webhook signatures and delivery idempotency.
- Fetch source at a specified SHA, publish a dedicated repair branch, and open a PR only when the patch is eligible.
- Detect stale base, revoked permissions, rate limits, and conflict cases.

**Gate:** end-to-end tests use a dedicated test repository; no writes occur to the default/protected branch; PR creation includes evidence and verification summary.

### Phase 7 — Production hardening and release

- OIDC/auth configuration, roles, quota enforcement, retention, backup/restore, operations dashboard, alerts/runbooks.
- Threat model review and adversarial testing.
- Load testing and sandbox isolation tests.
- SBOM, image scanning, release pinning, migration/rollback documentation.

**Gate:** all release gates in Section 17.2 pass and an operator can deploy, monitor, back up, restore, upgrade, and roll back using documentation.

---

## 21. Operational defaults

All defaults must be configurable by administrators, but production must start conservatively. Suggested starting values should be validated by load/security testing rather than treated as universal truths.

- One active repair per repository until overlapping-patch safety is demonstrated.
- Small bounded repair attempt count; no unbounded agent loop.
- Report-only mode as the initial repository default.
- Autorepair enabled only for an explicit allowlist of low-risk categories.
- No automatic PR creation until the repository connection and publication policy are explicitly enabled.
- No automatic merging or deployment.
- Deny-by-default sandbox networking.
- Hard timeouts on each subprocess and model request.
- Strict output and artifact size caps.
- Require evidence and full verification for `verified` status.
- Retain audit events longer than transient logs; configure artifact retention separately.
- Pause processing and alert when a critical security control is misconfigured.

---

## 22. Definition of production-ready

AutoFix OS may be described as production-ready only when all of the following are true for a documented, bounded support matrix:

- Local repository scans work end to end without modifying the user's active worktree.
- GitHub integration supports selected repositories and least-privilege access.
- The exact source commit for every scan and repair is recorded.
- Real scanners run in a separate, restricted execution plane.
- Scanner failures are not misrepresented as clean results.
- Findings are normalized, deduplicated, and linked to immutable evidence.
- Repair plans are structured and policy-checked before edits occur.
- Patches are isolated, constrained, and associated with the base SHA.
- Required tests, rescans, and diff rules gate acceptance independently from the LLM.
- Failed, skipped, unavailable, and inconclusive checks are represented honestly.
- Retries, deadlines, quotas, leases, cancellation, and recovery are enforced.
- Duplicate requests and webhook deliveries are idempotent.
- Every state transition and external side effect is auditable.
- Untrusted execution cannot access control-plane secrets or internal services.
- Authentication, resource-level authorization, tenant scoping, and rate limits are tested.
- Logs and model inputs are redacted according to policy.
- Backups have been restored successfully in a test exercise.
- CI, migration tests, dependency scanning, image scanning, and release procedures are documented and enforced.
- Operators have working health checks, metrics, alerts, runbooks, retention settings, and recovery instructions.
- A known-issue evaluation corpus demonstrates the actual behavior and limitations of supported repair types.
- The product reports its coverage and residual uncertainty rather than claiming exhaustive detection.

“Production-ready” applies only to the tested deployment profile, configuration, and supported project matrix. It does not mean every language, scanner, workload, or vulnerability class is supported.

---

## 23. Repository deliverables

The implementation repository should include at least:

```text
autofix-os/
├── apps/
│   ├── api/
│   ├── dashboard/
│   └── cli/
├── services/
│   ├── scheduler/
│   ├── worker/
│   └── sandbox_broker/
├── engine/
│   ├── repository/
│   ├── discovery/
│   ├── scanners/
│   ├── findings/
│   ├── prioritization/
│   ├── diagnosis/
│   ├── planning/
│   ├── patching/
│   ├── verification/
│   ├── orchestration/
│   ├── llm/
│   ├── github/
│   ├── policy/
│   ├── audit/
│   └── telemetry/
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── system/
│   ├── e2e/
│   ├── security/
│   └── fixtures/
├── deploy/
│   ├── compose/
│   ├── proxy/
│   └── monitoring/
├── docs/
│   ├── architecture.md
│   ├── threat-model.md
│   ├── api.md
│   ├── operations.md
│   ├── security.md
│   ├── backup-restore.md
│   └── supported-matrix.md
├── scripts/
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── lockfile
├── alembic.ini
├── README.md
├── SECURITY.md
├── CONTRIBUTING.md
└── LICENSE
```

The exact frontend/CLI and worker packaging can change, but equivalent separation of concerns and deliverables must remain.

---

## 24. Instructions to the implementation agent

When using this specification as a coding-agent brief:

1. Inspect the existing repository before changing anything. Preserve existing user work and report the actual current state.
2. Produce a short implementation plan mapped to the phases and acceptance gates in this document.
3. Implement working end-to-end vertical slices; do not substitute placeholder functions, fake scan results, mock success statuses, or nonfunctional UI controls for required behavior.
4. Before adding dependencies, justify the need and pin compatible versions in the project's lockfile.
5. Write tests alongside each feature. Include failure-path and security tests, not only happy-path tests.
6. Run formatting, linting, type checks, migrations, unit tests, integration tests, and relevant security checks. Report commands and real results.
7. Never claim a check passed unless it was actually executed and passed in the current environment.
8. If an external credential, model provider, GitHub App, or sandbox runtime is unavailable, implement the interface and deterministic test doubles, document the blocker, and do not fake a successful external integration.
9. Keep generated changes scoped. Do not silently rewrite unrelated files or suppress findings to make checks pass.
10. Do not enable autonomous repair by default until sandbox isolation and verification gates have passed their tests.
11. Do not deploy or publish to external services without explicit authorization.
12. End each phase with: implementation summary, changed files, commands executed, test results, known gaps, and the next acceptance gate.

The objective is a maintainable, secure system that performs real work—not a demo that merely looks complete.

---

## 25. Reference documentation

Verify current official documentation and supported versions during implementation. These links are starting points, not substitutes for version-specific compatibility checks.

- FastAPI: <https://fastapi.tiangolo.com/>
- Pydantic: <https://docs.pydantic.dev/>
- SQLAlchemy: <https://docs.sqlalchemy.org/>
- Alembic: <https://alembic.sqlalchemy.org/>
- PostgreSQL: <https://www.postgresql.org/docs/>
- Redis: <https://redis.io/docs/>
- Docker security: <https://docs.docker.com/engine/security/>
- Git documentation: <https://git-scm.com/doc>
- GitHub Apps: <https://docs.github.com/en/apps/creating-github-apps>
- GitHub webhook security: <https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries>
- Semgrep: <https://semgrep.dev/docs/>
- CodeQL: <https://codeql.github.com/docs/>
- OSV-Scanner: <https://google.github.io/osv-scanner/>
- Gitleaks: <https://github.com/gitleaks/gitleaks>
- Trivy: <https://trivy.dev/latest/>
