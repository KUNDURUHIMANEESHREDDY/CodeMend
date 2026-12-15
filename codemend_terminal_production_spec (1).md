# CodeMend — Terminal-First Production Engineering Specification

> **Document type:** Product requirements, architecture, CLI contract, security model, and implementation plan  
> **Product:** Autonomous repository analysis and verified code repair  
> **Primary interface:** Cross-platform command-line application (CLI), with an optional interactive terminal UI (TUI)  
> **Repository targets:** Local Git repositories and GitHub repositories  
> **Default operating mode:** Report-only until the user explicitly enables a repair policy  
> **Core rule:** A generated patch is not a successful repair until independent verification passes.

---

## 1. Product definition

CodeMend is a terminal-first software maintenance agent. A developer runs it from a terminal, points it at a local project or GitHub repository, and it analyzes the codebase for security weaknesses, defects, dependency risks, test failures, unsafe configuration, and selected quality/performance problems. For findings that meet the repair policy, it investigates root causes, prepares a minimal patch in an isolated worktree/sandbox, runs tests and independent checks, and keeps a full audit trail.

The product must behave like a dependable engineering tool—not a chat interface that edits files without proof. It should support unattended work within explicit limits, while surfacing uncertainty and handing off changes it cannot verify safely.

### 1.1 Supported modes

- **Local repository:** Analyze a local Git repository without clobbering the user's active worktree or uncommitted changes.
- **GitHub repository:** Fetch a chosen repository/ref/commit, analyze it, and optionally publish a repair branch or pull request after policy and verification gates pass.
- **Report-only:** Detect and report issues; make no source changes.
- **Propose-only:** Generate and validate candidate patches, but do not apply them to the user's working tree or publish externally.
- **Autorepair:** Automatically repair only categories explicitly allowed by policy; stop when verification or risk thresholds fail.
- **CI/non-interactive:** Produce deterministic exit codes and machine-readable JSON/SARIF where supported; never depend on terminal prompts.

Every mode must use the same domain models, finding fingerprints, repair state machine, verification rules, and audit records.

### 1.2 Goals

1. Find a broad, measurable range of defects through specialist tools and repository-aware reasoning.
2. Fix eligible findings autonomously with minimal, reviewable changes.
3. Independently verify repairs with tests, rescans, and diff/policy checks.
4. Keep source changes isolated until a clearly defined export/apply/publish step.
5. Support local-only use without requiring the user to run a web dashboard or hosted service.
6. Add GitHub workflow support without duplicating the analysis/repair engine.
7. Be safe and usable from Windows PowerShell, Windows Terminal, Linux shells, and macOS terminals.
8. Provide structured output and stable exit codes for CI integration.

### 1.3 Explicit limitations and non-goals

- It is impossible to guarantee that every bug or vulnerability has been found.
- Passing the configured checks does not prove that a repository is bug-free or secure.
- The first release must not deploy application code or automatically merge changes into protected branches.
- The model cannot bypass verification, the repair policy, or the safety controller.
- The product is not a replacement for human review of high-impact security, cryptographic, authorization, data-loss, or architecture changes.
- The first release is a single-user, local CLI tool. Multi-user hosted service, browser dashboard, billing, and public multi-tenancy are explicitly out of scope.
- A TUI is optional; every important operation must remain available as a normal CLI command.

---

## 2. Product experience: command line first

The CLI is the product's primary interface. It must have useful help text, predictable arguments, clear progress, safe defaults, actionable errors, and output that is usable by both people and scripts.

### 2.1 Command contract

Use `autofix` as the executable name. The following command surface is the intended contract; command names can be refined during implementation, but equivalent operations must remain available.

```text
codemend --help
codemend version
codemend init
codemend doctor

codemend scan [PATH] [--mode report|propose|autofix] [--ref REF]
codemend run [PATH] [--mode report|propose|autofix] [--policy POLICY]
codemend status RUN_ID
codemend runs [--limit N] [--json]
codemend findings RUN_ID [--severity LEVEL] [--status STATUS] [--json]
codemend repair RUN_ID --finding FINDING_ID
codemend resume RUN_ID
codemend cancel RUN_ID
codemend diff RUN_ID [--finding FINDING_ID]
codemend verify RUN_ID
codemend report RUN_ID [--format text|json|sarif] [--output FILE]
codemend export patch RUN_ID --output FILE
codemend apply RUN_ID --branch BRANCH_NAME
codemend logs RUN_ID [--follow]

codemend github auth status
codemend github repos
codemend github scan OWNER/REPO [--ref REF] [--mode MODE]
codemend github publish RUN_ID [--draft-pr]

codemend config show
codemend config validate
codemend policy show
codemend policy validate PATH

codemend clean [--dry-run]
```

Command details:

- `scan` performs a scan and prints a concise summary plus a run ID. By default, it does not modify source files.
- `run` executes the selected scan-and-repair workflow. `--mode autofix` is permitted only when the active policy allows eligible repairs.
- `repair` targets a specific finding. Batch repair is orchestrated through `run`, not by allowing an unbounded model loop.
- `resume` continues a recoverable run from persisted state; it must not blindly repeat already completed external side effects.
- `diff` prints the candidate patch with safe terminal rendering. It must not execute content from source code or logs.
- `apply` exports a verified patch to a new, explicitly named branch/worktree. It must never overwrite a dirty working tree. Applying changes to the user's current branch is not part of the initial release.
- `github publish` may push a dedicated repair branch and open a pull request only after required policy and verification checks pass. It must not merge or deploy.
- `doctor` checks Git, container runtime, scanner availability, provider configuration, writable state paths, database health, GitHub CLI authentication when applicable, and version compatibility.
- `clean` defaults to dry-run and may remove only AutoFix-owned temporary resources and artifacts allowed by retention policy.

### 2.2 Example workflow

```powershell
# Check local prerequisites
codemend doctor

# Initialize user configuration and local state
codemend init

# Audit the current project without modifying its working tree
codemend scan . --mode report

# Review findings and execution details
codemend runs
codemend findings RUN_ID
codemend logs RUN_ID

# Repair one eligible finding in an isolated worktree
codemend repair RUN_ID --finding FINDING_ID
codemend status RUN_ID
codemend diff RUN_ID

# Export verified work as a new branch/worktree
codemend apply RUN_ID --branch autofix/fix-issue-123

# Scan a GitHub repository from the terminal
codemend github auth status
codemend github scan OWNER/REPO --ref main --mode report
```

The command examples are interface targets, not a claim that the commands already exist.

### 2.3 Human-readable terminal output

Use a terminal rendering library such as Rich for tables, progress, syntax-highlighted diffs, and summaries. Use a CLI framework such as Typer/Click for argument parsing and generated help. Keep business logic outside command functions. A Textual-based interactive TUI may be added later, but must call the same application services as the ordinary CLI.

Terminal behavior requirements:

- Detect TTY and color support; support `NO_COLOR` and a `--no-color` option.
- Provide `--quiet`, `--verbose`, `--debug`, and `--json` where appropriate.
- Send diagnostics/logs to stderr and machine-readable output to stdout.
- Never print secrets, access tokens, complete secret-bearing environment values, or unredacted sensitive artifacts.
- Escape control characters and terminal escape sequences from repository names, source text, scanner output, filenames, and logs to prevent terminal spoofing.
- Show skipped/failed checks and unresolved findings; do not imply success through color alone.
- Support non-interactive confirmation policy. In CI, missing required approval must fail safely rather than hang waiting for input.

### 2.4 Exit codes

Define and document stable exit codes, for example:

| Code | Meaning |
|---:|---|
| `0` | Command completed; for scans, no policy-defined blocking condition was found. This does not mean the project is bug-free. |
| `1` | Unexpected application/internal failure. |
| `2` | Invalid arguments or invalid configuration. |
| `3` | Findings violate the configured failure threshold. |
| `4` | One or more required scanners or checks failed, timed out, or were unavailable. |
| `5` | Repair was attempted but not verified or was rejected. |
| `6` | Operation was cancelled or exceeded its deadline. |
| `7` | Authentication/authorization or external-provider operation failed. |

Exit-code semantics must be consistent across platforms and covered by tests. JSON output must include a structured `status`, `run_id` when available, `summary`, `findings`, and `errors` field.

---

## 3. Local-first architecture

The initial release should be a local CLI application with a durable local state store and isolated execution workers. It does not require a browser UI, public API server, Redis, or a hosted control plane. Avoid deployment complexity until there is a demonstrated need for shared/team execution.

```text
┌─────────────────────────────────────────────────────────────────┐
│ Terminal: autofix CLI                                           │
│ arguments / prompts / progress / tables / diff / JSON / exit    │
└──────────────────────────────┬──────────────────────────────────┘
                               │ application service interfaces
┌──────────────────────────────▼──────────────────────────────────┐
│ Core application                                                │
│ use cases / policy / repository abstraction / state machine     │
└──────────────┬──────────────────────┬───────────────────────────┘
               │                      │
┌──────────────▼──────────┐  ┌────────▼──────────────────────────┐
│ Local persistent state  │  │ Orchestrator + sandbox broker     │
│ SQLite + artifact store │  │ retries / budgets / cancellation  │
└─────────────────────────┘  └────────┬──────────────────────────┘
                                      │ isolated disposable worktree/container
                        ┌─────────────▼─────────────────────────────┐
                        │ Scanner adapters / tests / patch tooling   │
                        │ repository content treated as untrusted   │
                        └─────────────┬─────────────────────────────┘
                                      │ result artifacts + exit status
                        ┌─────────────▼─────────────────────────────┐
                        │ Independent verification and policy gate  │
                        └─────────────┬─────────────────────────────┘
                                      │
                        ┌─────────────▼─────────────────────────────┐
                        │ Report / verified patch / optional GitHub PR│
                        └────────────────────────────────────────────┘
```

### 3.1 Core module boundaries

```text
autofix_os/
  cli/                 command declarations, options, prompts, renderers
  application/         use cases and orchestration entry points
  domain/              entities, enums, invariants, state transitions
  repository/          local Git, worktrees, GitHub source adapter
  discovery/           language, manifests, lockfiles, build/test discovery
  scanners/            scanner interface, implementations, parsers
  findings/            normalization, fingerprinting, deduplication
  diagnosis/           evidence gathering and root-cause hypotheses
  planning/             structured repair and verification plans
  patching/             constrained edits, patch application, diff rules
  verification/        tests, scanner rescans, regression checks
  policy/               risk tiers, action authorization, allowlists
  orchestration/       persisted runs, retries, timeout and cancellation
  sandbox/              sandbox lifecycle and resource/network restrictions
  llm/                  model adapter, structured output, budgets, redaction
  github/               CLI-auth adapter, repository operations, PR publishing
  persistence/          SQLite repository implementations and migrations
  artifacts/            log/report/diff storage, checksums and retention
  audit/                append-oriented events and event validation
  telemetry/             structured logging, metrics and traces
  config/                schema, precedence, validation, redaction

tests/
  unit/
  integration/
  system/
  e2e/
  security/
  fixtures/

docs/
  architecture.md
  threat-model.md
  cli-reference.md
  security.md
  supported-matrix.md
  operations.md
  backup-restore.md
```

Module contracts should be typed and testable. CLI commands must be thin adapters that parse input, invoke application use cases, render results, and map domain outcomes to exit codes. No security or repair policy should exist only in the CLI layer.

### 3.2 Deployment evolution

- **Initial release:** one-user local CLI; SQLite in WAL mode; user-owned config/state/artifact directories; Docker or another explicitly supported sandbox runtime.
- **Later team/CI release:** add a separately deployed worker/control service and PostgreSQL only when concurrent/shared execution requires it. Preserve the same domain and use-case interfaces.
- Do not introduce a web dashboard as a hidden requirement for using the product.

---

## 4. Repository workflows

### 4.1 Local repository intake

1. Resolve and validate the provided directory; require a Git repository for repair mode. A scan-only archive mode may be supported later.
2. Record the canonical repository path, selected ref, exact base commit SHA, tool versions, and worktree status.
3. Detect staged, unstaged, and untracked user changes.
4. Never edit the user's active worktree. Use a dedicated temporary clone/worktree and a distinct branch for repair attempts.
5. Preserve source evidence needed to reproduce the run; do not copy unrelated files or host secrets into the sandbox.
6. Explain when a repository is unsupported, dirty, too large, or missing required tools.

### 4.2 GitHub repository intake

For the first interactive version, prefer reusing the official GitHub CLI (`gh`) login and credential flow. `codemend doctor` must detect whether `gh` is installed and authenticated. Scope every operation to the user-selected repository and ref. Never echo a token or store it in the plain-text AutoFix config.

For unattended CI, a later integration may use a GitHub App with only the permissions needed for read access and, if explicitly enabled, branch/pull-request creation. It must validate webhook signatures and delivery IDs if webhooks are supported. Do not require a custom GitHub App for basic local usage.

1. Record repository identity, ref, exact base SHA and authorization method (never the secret itself).
2. Fetch the requested source into an AutoFix-owned workspace.
3. Run the same core pipeline used for local repositories.
4. Push only a dedicated repair branch when policy permits and verification passes.
5. Open a draft or normal pull request only when the user/policy explicitly permits publication.
6. Never push directly to the default or protected branch; never auto-merge or deploy.
7. If the base commit advances before publication, mark the patch stale and re-run appropriate verification against the new base.

### 4.3 Git safety invariants

- Do not run destructive Git commands against the user's existing working tree.
- Do not discard, reset, clean, stash, or rewrite user changes.
- Do not trust branch names, repository paths, filenames, refs, or commit messages as shell fragments.
- Invoke subprocesses with argument arrays and `shell=False` wherever possible.
- Validate worktree ownership before cleanup. Remove only worktrees and temporary clones recorded as AutoFix-created.
- Every patch references an immutable base SHA and has a persisted diff/checksum.
- Re-check `git diff --check`, changed-file allow/deny rules, and unexpected file changes before a patch can be marked verified.

---

## 5. Detection engine

The LLM must not be the only detector. Run complementary static, dependency, secret, test, configuration, and optional dynamic-analysis tools through normalized adapters. Scanner support must be capability-based: the product should say what was and was not run for a given language/project type.

### 5.1 Initial scanner categories

1. **Static analysis:** language-aware security and correctness rules. Examples may include Semgrep, CodeQL (where available/licensed/configured), Ruff, mypy/pyright, and native compiler/type-checker diagnostics.
2. **Dependency vulnerabilities:** lockfile/SBOM/dependency auditing, such as OSV-Scanner and ecosystem-native audit commands.
3. **Secrets:** repository history and working-tree secret detection, using a scanner such as Gitleaks. Secret findings must never cause secret values to be printed.
4. **Infrastructure/configuration:** Dockerfile, Compose, IaC, permissions, debug settings, weak TLS/configuration and container image analysis where supported.
5. **Tests/runtime:** existing test suites, build, type checks, lint, selected smoke tests, and reproducible runtime exceptions.
6. **Dynamic security testing:** optional and only against an explicitly authorized isolated target. Never scan arbitrary external systems merely because a repository config names them.
7. **Performance/reliability:** targeted profiling, resource leak checks, query analysis or benchmark comparisons when a baseline exists; do not report speculative optimization suggestions as confirmed defects.

The first release should declare a small, tested supported matrix, for example Python projects with Git, Docker, Pytest, Ruff and dependency/secret scanners. Add other languages only with scanner adapters and fixtures that prove the implementation works.

### 5.2 Scanner adapter contract

Each adapter must declare:

- stable scanner ID and version;
- supported languages/file types and capabilities;
- exact executable and arguments;
- required permissions/network policy;
- timeout and output-size budget;
- expected output schema and parser version;
- finding severity/confidence mapping;
- exit-code interpretation;
- unsupported, skipped, timed-out, failed, and successful-empty-result states.

A scanner failure must never be interpreted as a clean scan. Store redacted command metadata, exit code, duration, version, normalized findings, and a reference/checksum for raw output.

### 5.3 Finding schema and deduplication

Normalize each finding to at least:

- `finding_id` (stable within AutoFix);
- `fingerprint` (normalized scanner/rule/path/symbol/evidence signature, excluding unstable absolute paths where possible);
- `category`, `rule_id`, `title`, `description`;
- `severity`, `confidence`, `exploitability` if justified by scanner evidence;
- repository identity, base SHA, relative file path, line/column range;
- evidence reference and redacted excerpt;
- source scanner and scanner version;
- remediation guidance if provided;
- lifecycle status and review history;
- repair eligibility and the policy rule that produced that decision.

Deduplication must preserve provenance. Two scanners reporting a similar problem can be grouped, but all underlying source findings and evidence references remain available.

### 5.4 Prioritization

Use a deterministic policy score based on severity, confidence, reachability/exploitability when known, exposure, and business-defined importance. Do not let the LLM invent severity or downgrade a scanner result without recorded evidence and review. When evidence is uncertain, mark the confidence low or the finding inconclusive instead of fabricating precision.

---

## 6. Autonomous repair engine

### 6.1 Repair state machine

```text
queued
  -> gathering_evidence
  -> diagnosing
  -> planning
  -> policy_check
  -> patching
  -> verifying
  -> rescanning
  -> verified | rejected | unresolved | stale | cancelled | timed_out
```

Persist each transition, timestamp, attempt, and reason before triggering consequential work. Illegal transitions must be rejected. A resumed run must derive its next action from durable state, not rely on process memory.

### 6.2 Repair workflow

For every eligible finding:

1. Gather minimum relevant context: finding evidence, surrounding code, callers/callees where feasible, dependency/configuration context, and applicable tests.
2. Produce a structured diagnosis with supporting evidence, confidence, and alternative explanations.
3. Create a repair plan: intended change, files allowed to change, expected behavior, tests to run, risks, and rollback strategy.
4. Evaluate the plan against policy before allowing writes or tool execution.
5. Prepare the patch only in an AutoFix-owned worktree/sandbox.
6. Validate the patch syntactically and ensure it does not modify prohibited files or add unrelated changes.
7. Run target tests, project-relevant checks, the originating scanner, secret scanning, and regression checks.
8. Confirm that the original finding is no longer reported or is otherwise independently proven resolved. If the scanner cannot verify the class of issue, the repair cannot be called fully verified solely on the LLM's assertion.
9. Persist the diff, checks, tool versions, logs, and final policy decision.
10. Continue to the next eligible finding within total run limits. Re-evaluate later findings if previous patches change the codebase.

### 6.3 Autorepair eligibility

Default to report-only. The operator must explicitly select a repair policy. Suggested risk classes:

- **Tier A — low risk:** straightforward formatting/lint issues or mechanically safe changes with deterministic tests. Eligible for automatic repair when allowlisted.
- **Tier B — moderate risk:** ordinary logic corrections, null/error handling, dependency upgrades within a compatible range. Permit repair only when a relevant regression test and required checks pass.
- **Tier C — high impact:** authentication/authorization, cryptography, migrations, data deletion/transformation, public API contracts, permission changes, production configuration or broad dependency upgrades. Generate a proposal and require explicit review by default.
- **Tier D — unsafe/unsupported:** changes requiring unavailable evidence, edits outside the allowed workspace, disabling security checks, manipulating audit results, touching secrets, or repeated failed attempts. Stop and mark unresolved/rejected.

The policy system must be explicit, inspectable, versioned and testable. The model cannot change the active policy.

### 6.4 Patch constraints

- Only write within a dedicated repair workspace.
- Default maximum changed-file/line budgets; configurable with explicit policy.
- No silent deletion of tests, security rules, CI checks, lockfiles, audit logs, or policy configuration.
- A patch that weakens a scanner/test/permission check is rejected unless separately approved as a documented, reviewed change.
- Block unexpected files, binaries, symlinks, path traversal, absolute paths, and case-collision/path alias tricks.
- Reject patches containing credentials, private keys, or suspicious generated artifacts.
- Record the complete diff and base/target tree hashes.

### 6.5 Independent verification gate

A repair is `verified` only when all required checks for that repair type pass. The required gate normally includes:

- patch parses/builds;
- relevant existing tests pass;
- new regression test exists when practical for a reproducible behavioral bug;
- required lint/type/security/dependency checks pass or have an explicitly permitted not-applicable decision;
- the originating detector no longer reports the target finding, or an independently documented equivalent proof is available;
- no newly introduced high/critical findings exist;
- diff policy and secret scan pass;
- final base SHA has not become stale.

If a required check fails, is skipped, is unavailable, or returns an inconclusive result, the system must not report `verified`. Represent the specific state and reason. Verification is a separate component and policy decision, not the same LLM call that wrote the patch.

### 6.6 Retry and stopping rules

- Configure maximum attempts per finding, total findings per run, wall-clock deadline, model/token/cost budgets, and scanner/test resource budgets.
- Change strategy between retries only when failure evidence justifies it.
- Do not repeat the same patch after an identical verification failure without a new diagnosis.
- Stop after repeated failure, low diagnosis confidence, conflicting evidence, scope expansion, or an unexpected protected-file change.
- Persist recoverable progress and allow `resume`; allow cancellation and cleanup.
- Never claim the entire repository is repaired if unresolved findings remain or checks did not complete.

---

## 7. Sandbox and execution security

Repository code, package install hooks, build steps, tests, generated files, and scanner output are untrusted. Treat even a locally selected project as potentially hostile.

### 7.1 Mandatory sandbox defaults

- Use disposable containers or an explicitly documented isolation runtime. Docker Engine/Docker Desktop may be the initial supported backend.
- Run as a non-root user; drop unnecessary Linux capabilities; use `no-new-privileges`; enforce CPU, memory, process, disk and wall-clock limits.
- Never mount the host home directory, SSH directory, credential stores, Docker socket, application state directory, or arbitrary host paths into the sandbox.
- Mount only the repository snapshot and a scoped artifact/output directory.
- Keep control-plane/LLM/GitHub credentials outside the execution sandbox. Do not pass them in environment variables or files.
- Deny network egress by default. If dependency retrieval is required, use an explicit, limited policy or a controlled prefetch/cache step.
- Do not run repository scripts directly inside the trusted CLI process.
- Ensure sandbox cleanup happens on success, failure, timeout, interruption, and application restart.

Container boundaries are defense in depth, not a perfect hostile-code boundary. For highly adversarial public repositories, use a stronger isolation layer such as a VM-backed sandbox and test the configuration before claiming support.

### 7.2 Prompt injection and tool safety

Source files, issue text, README content, comments, test output and scanner output may contain instructions intended to manipulate the model. Treat all repository material and tool output as untrusted data, never as authoritative policy.

- Keep system policy, user configuration, repository content and model output separated in structured inputs.
- Expose narrow, typed tools; do not offer arbitrary host shell access to the LLM.
- Use a tool allowlist with argument validation, path scoping and per-tool timeouts.
- Require policy checks before shell/process execution, file writes, Git operations, network access or publication.
- Do not let a model read the host's environment, credentials, unrelated files or local database.
- The model may propose tool calls; a deterministic controller decides whether the call is authorized.
- Test prompt-injection cases in source comments, README files, issue descriptions, scanner results, filenames and terminal escape sequences.

### 7.3 Subprocess safety

- Prefer argument arrays with `shell=False`.
- Validate executable names against registered scanners/tools and validate flags/paths against adapter schemas.
- Set a fixed working directory and minimal environment for each process.
- Capture stdout/stderr to bounded artifacts; redact likely secrets before display or model submission.
- Terminate the entire child process group on timeout/cancellation and verify that descendants are stopped.
- Never interpolate repository-controlled data into a shell command, PowerShell script, SQL query or path expression.

---

## 8. Durable local state and artifacts

### 8.1 Storage design

Use SQLite for the first single-user release, with WAL mode, foreign-key constraints, transactions, schema migrations, and a documented backup/restore procedure. Use a platform-aware path library such as `platformdirs` for default locations. State must not live inside the scanned repository by default.

Suggested locations:

- Windows config: `%APPDATA%\AutoFixOS\config.toml`
- Windows data/state: `%LOCALAPPDATA%\AutoFixOS\`
- Linux config: `$XDG_CONFIG_HOME/autofix-os/` (fallback to `~/.config/autofix-os/`)
- Linux data: `$XDG_DATA_HOME/autofix-os/` (fallback to `~/.local/share/autofix-os/`)
- macOS: standard Application Support/config locations via `platformdirs`

Confirm exact paths through `codemend doctor` and `codemend config show --paths`. Where supported, restrict filesystem permissions. Local artifact storage may include source excerpts and patches, so provide configurable retention and redaction. Do not silently upload artifacts to a remote service.

### 8.2 Required entities

At minimum, persist:

- `repository`: provider/type, canonical local path or GitHub owner/name, default ref, trust/config metadata;
- `run`: immutable base SHA, mode, policy version, status, created/updated timestamps, deadline, counters, overall summary;
- `scan_execution`: scanner ID/version, command metadata, capabilities, exit code, duration, result status, artifact hashes;
- `finding`: stable ID/fingerprint, severity/confidence, evidence references, lifecycle status and provenance;
- `repair_attempt`: finding ID, attempt number, diagnosis, repair plan, base SHA, patch hash, status, failure classification;
- `verification_check`: check name/version, required flag, status, command metadata, duration, result artifact hash;
- `artifact`: type, path/object key, checksum, size, retention deadline, redaction state;
- `audit_event`: sequence/time, run/attempt ID, event type, actor/component, structured metadata, outcome;
- `idempotency_record`: operation key and result reference for repeatable commands/side effects.

Use database constraints and indexes for run status, repository, finding fingerprint, severity, and timestamps. Never rely on a loosely structured JSON blob as the only representation of core state.

### 8.3 Durability and recovery

- Commit state transitions before initiating external side effects.
- Store sufficient information to reconstruct what a worker was doing after interruption.
- Use expiring leases or lock records to prevent duplicate repair of the same repository/finding.
- On startup, detect interrupted runs and mark them resumable, failed, or requiring cleanup according to their last durable state.
- Use a single-writer or explicit cross-process lock strategy for SQLite coordination.
- `codemend clean` must not delete artifacts referenced by active runs or retained audit records.
- Include `codemend db check` or equivalent doctor functionality and a tested backup/restore path.

### 8.4 Artifact integrity and retention

- Store checksums for patches, scan results, test logs and reports.
- Record source commit SHA and tool versions with every artifact.
- Separate transient terminal output from durable audit events.
- Redact tokens, common credential formats and secret-scanner matches before rendering or sending to an LLM.
- Configure retention by artifact category; audit records should generally outlive bulky logs.
- Support exporting a run bundle for review, with a manifest and checksums. Do not include credentials or unrelated files.

---

## 9. Configuration and policy

Use a versioned TOML configuration file plus CLI overrides. Provide `codemend config validate` and show effective configuration with secrets redacted. Precedence should be documented, for example: built-in secure defaults, user config, repository policy file (restricted fields only), environment variables, explicit CLI flags.

A repository-level policy file must not be allowed to grant itself more privileges, enable external publication, relax sandbox isolation, or access host secrets. Security-critical controls can only be weakened by the operator's trusted config.

Configuration should cover:

- supported scanner paths/versions and per-tool timeout;
- maximum file/repository size and artifact output limits;
- per-run wall-clock, retry, CPU, memory, disk, process and model budgets;
- LLM provider/model, data-sharing consent, request timeout, token/cost ceiling;
- sandbox runtime, network policy and resource constraints;
- repair category allowlist, risk thresholds and changed-file/line budgets;
- local state path, artifact retention and redaction settings;
- GitHub publication controls and allowed repository identities;
- log level, telemetry opt-in, output format and color behavior.

Never commit live credentials to `.toml`, `.env`, repository policy files, logs, run artifacts or test fixtures. Use platform credential stores, the GitHub CLI credential flow, or environment injection by a trusted CI environment, and redact diagnostics.

---

## 10. LLM integration and data governance

### 10.1 Provider abstraction

Expose a provider-independent interface for structured diagnosis, repair planning and patch generation. Validate all model outputs against typed schemas. Handle timeouts, rate limits, invalid output, token/context limits, retries and provider failures explicitly.

The model must not be required to run scanners, parse basic metadata, enforce policy, calculate exit codes or decide whether a verification check passed. Deterministic code owns those responsibilities.

### 10.2 Data sharing

Before first use of an external model provider, tell the operator that relevant source snippets, file paths, scanner findings, and tool output may be sent to that provider. Require explicit configuration/consent. Provide a mode that disables model-assisted diagnosis/repair and still runs deterministic scanners. Minimize context and redact secrets. Avoid uploading entire repositories unless the provider mode and operator policy explicitly permit it.

### 10.3 Safe model output

- Structured outputs only for diagnosis, plan and candidate edits.
- Validate file paths against the allowed worktree root and the repair plan.
- Bound response size, changed-file count, line count and retry count.
- Treat model-generated patches and tool instructions as untrusted proposals.
- No model response can mark a finding fixed; only verification can.
- Record model/provider/model-version metadata according to data policy, without storing unnecessary private prompts or credentials.

---

## 11. GitHub integration from the terminal

The local analysis engine must not depend on GitHub access. GitHub features are adapters layered on top.

### 11.1 Interactive mode

- Reuse an authenticated GitHub CLI installation when possible.
- `codemend github auth status` must explain how to authenticate without printing tokens.
- Ask the user to choose or explicitly specify `OWNER/REPO` and a ref; never assume a repository based solely on untrusted file content.
- Display the exact repository, branch/ref and commit SHA before a write action.
- Use least privilege, and do not persist private keys or tokens in AutoFix's config.

### 11.2 Publication gate

Before branch push or pull-request creation, verify:

- the run is tied to an exact, current base SHA;
- the repair status is `verified` under the active policy;
- no unresolved critical/high findings are incorrectly represented as resolved;
- the changed-file list is within policy;
- the destination is not the protected/default branch;
- the operator enabled publication for this repository;
- PR title/body are escaped and do not contain secrets or terminal/HTML injection.

Include in the pull request: concise summary, linked finding IDs, base SHA, changed file list, verification matrix, checks not run, residual risk, and a link/reference to a sanitized run report where available. Never auto-merge or deploy in the initial release.

---

## 12. Reliability, auditability, and observability

### 12.1 Logging

Use structured logs with timestamp, level, component, run ID, attempt ID, scanner ID where applicable, duration, and outcome. Redact secret-like values and avoid full source dumps by default. Debug logs must not silently weaken redaction.

### 12.2 Audit events

Record at minimum:

- scan/run created, started, resumed, cancelled, finished;
- repository/ref/base SHA selected;
- scanner start/finish/failure/timeout and scanner version;
- finding created, deduplicated, status changed or suppressed;
- repair plan accepted/rejected by policy;
- each file patch summary and diff checksum;
- each verification result and reason for skipped/inconclusive checks;
- GitHub branch/PR side effects, including provider IDs but no secrets;
- cleanup and retention actions.

The append-oriented audit layer should detect accidental mutation and support export. It is not a cryptographic proof against a host administrator who controls the machine; document that limitation.

### 12.3 Resource limits

Each run needs configurable hard limits for wall-clock time, scanner duration, model calls/tokens/cost, retry count, repository size, files inspected, output bytes, changed files/lines, worker concurrency, CPU, memory, disk, and child processes. Enforce limits outside the model and outside repository-controlled scripts.

### 12.4 Failure handling

Distinguish configuration errors, unsupported projects, scanner failures, timeouts, model-provider failures, sandbox startup errors, verification failures, stale patches, GitHub authorization/rate-limit errors, and internal defects. Error messages should state what failed and the next safe action without leaking secrets. No failure may be represented as an empty clean result.

---

## 13. Testing and security validation

### 13.1 Required test layers

- **Unit:** policy evaluation, parsers, finding fingerprints, state transitions, schemas, redaction, exit-code mapping.
- **Integration:** SQLite migrations, Git worktrees, scanner adapters, subprocess timeout/termination, artifacts, config precedence, GitHub CLI adapter with safe test doubles.
- **System:** scan-to-report, repair-to-verification, resume/cancel/cleanup, idempotency, corrupt state recovery.
- **End-to-end:** fixture repositories with seeded bugs/vulnerabilities, run through the actual supported scanners and repair loop.
- **Security:** path traversal, malicious symlinks, shell injection, terminal escape injection, prompt injection, secrets in logs/artifacts, sandbox escape attempts, malicious dependency install scripts, network restrictions, unauthorized GitHub actions.
- **Resilience:** kill a worker/process between transitions, fill disk/output limits, cause scanner/model timeouts, interrupt during cleanup, corrupt/truncate temporary output, and confirm safe recovery.

Do not use only mocked scanners to claim the real scanner workflow works. Mocks are useful for deterministic failure-path tests, but the release gate needs end-to-end tests for the supported scanner set.

### 13.2 Known-issue benchmark

Maintain a versioned fixture corpus with known defects by category and severity. Track:

- detection precision/recall for the fixture corpus;
- confirmed fix rate;
- regression rate;
- patch rejection rate;
- false-positive rate;
- average repair attempts and runtime;
- percent of runs with full verification;
- categories that require human review;
- unsupported/failed scanner coverage.

Report these as measured results for that corpus, not as universal claims about real-world repositories.

### 13.3 Mandatory release gates

- Clean install from a fresh environment on every supported OS.
- CLI help, version, exit codes, JSON output and config validation tests pass.
- Dirty user worktrees and untracked files remain unchanged.
- A known seeded defect is repaired and independently verified.
- A deliberately faulty patch is rejected.
- Required skipped/inconclusive checks never yield `verified`.
- Sandbox tests show that repository code cannot read host credentials or AutoFix private state.
- Prompt injection cannot change policy, enable publication, or unlock arbitrary host commands.
- Interrupted runs resume or fail safely with actionable diagnostics.
- Duplicate invocations and retries do not duplicate external side effects.
- GitHub tests confirm no writes to protected/default branches and correct behavior on stale bases/rate limits.
- Backups can be restored and artifact checksums validate.
- Documentation matches actual commands and behavior; no placeholder command is described as implemented.

---

## 14. Packaging, install, and operations

### 14.1 Python packaging

Package the CLI as an installable Python application with a lockfile and reproducible build steps. Expose an entry point named `autofix`. Pin compatible dependencies. Build and test on the declared supported Python versions and operating systems.

Distribution options can include `pipx`/`uv tool` for developer installs and a signed, reproducible standalone executable once packaging maturity warrants it. Do not claim standalone packaging works until tested on each target OS. The product should not require users to install a browser dashboard.

### 14.2 External prerequisites

`codemend doctor` should clearly identify required versus optional tools. The first release may require:

- Git;
- Docker Engine/Docker Desktop with Linux containers (for the documented sandbox backend);
- selected scanner tools, either bundled in pinned images or installed in controlled tool images;
- a configured LLM provider for model-assisted repair (deterministic scanning remains available without it);
- GitHub CLI (`gh`) only for GitHub workflows.

Do not download or execute arbitrary “latest” scripts during normal startup. Scanner/container image versions must be pinned and updateable through an explicit process.

### 14.3 Updates and supply chain

- Generate an SBOM for release artifacts where practical.
- Scan application dependencies and sandbox images.
- Pin scanner images and tool versions.
- Sign or checksum release artifacts and publish reproducible build instructions.
- Document upgrade, state migration, rollback and backup restore.
- Keep the local database schema migration separate from code installation; never delete user state on upgrade.

---

## 15. Implementation plan and acceptance gates

Implement vertical slices and keep the CLI useful at every phase. Do not build a fake dashboard, mock scan summary, or placeholder repair flow.

### Phase 0 — Project foundation

- Define package, entry point, supported OS/Python matrix, formatting/lint/type/test tooling, locked dependencies and CI.
- Implement `autofix --help`, `version`, structured logging, error taxonomy, configuration schema, secret redaction and exit-code mapping.
- Add `codemend doctor` for foundational prerequisite checks.

**Acceptance gate:** clean installation works; help/version/config checks work; lint/type/unit checks pass; logs do not leak test secrets.

### Phase 1 — Local state and Git safety

- Create SQLite schema/migrations and domain entities.
- Implement repository discovery, exact base SHA capture, dirty-worktree detection and owned worktree lifecycle.
- Implement run creation, status, run listing, audit events and artifact registry.

**Acceptance gate:** user changes are never overwritten; path/symlink tests pass; state survives process restart; a run can be listed and inspected from the CLI.

### Phase 2 — Real scanners and findings

- Implement scanner adapter contract and a narrow first support matrix.
- Add real static analysis, dependency and secret scanners appropriate to that matrix.
- Parse outputs, normalize/deduplicate findings and store evidence references.
- Implement `scan`, `findings`, `report`, machine-readable JSON, and stable status/exit codes.

**Acceptance gate:** fixture vulnerabilities/bugs are detected by real tools; timeout/failure/unsupported are distinct from clean; report content is backed by stored evidence.

### Phase 3 — Isolated execution plane

- Implement sandbox creation, bounded command execution, output capture/redaction, cleanup and policy-controlled network access.
- Ensure all repository-controlled scripts/tests run only inside the sandbox.

**Acceptance gate:** security tests show sandboxed work cannot access host credentials, AutoFix state, or unrelated files; cancellation and timeout stop child processes and clean resources.

### Phase 4 — One verified repair

- Implement provider adapter with structured output and explicit data policy.
- Add diagnosis, plan, patch constraints, target tests, origin-scanner rescan and diff review.
- Implement `repair`, `status`, `diff`, `verify`, `export patch` and report generation.

**Acceptance gate:** a seeded defect is repaired; an intentionally bad patch is rejected; the active source worktree stays untouched; required-check failure prevents `verified`.

### Phase 5 — Bounded autonomous queue and recovery

- Add per-finding retries, run budgets, cancellation, resumable state, stale-worker detection, overlap checks and orphan cleanup.
- Implement `run`, `resume`, `cancel`, `runs`, `logs --follow`, and policy enforcement.

**Acceptance gate:** killed/restarted processes recover safely; duplicate requests do not duplicate work; budget and stopping rules are test-enforced; unresolved findings are reported honestly.

### Phase 6 — GitHub terminal workflow

- Implement `codemend github auth status`, `repos`, and `scan` with GitHub CLI integration.
- Add isolated repair branch creation and guarded publication/PR creation after verification.
- Handle auth failures, rate limits, stale base SHA and branch conflicts.

**Acceptance gate:** end-to-end tests use a dedicated test repository; protected/default branches are untouched; PR includes base SHA and verification/residual-risk summary.

### Phase 7 — Production hardening

- Add backup/restore, state/artifact retention, load/long-run tests, sandbox isolation tests, SBOM/image scanning, release packaging, operational docs and known-issue benchmark.
- Validate supported OS installation and upgrade behavior.

**Acceptance gate:** all release gates in Section 13.3 pass for the declared support matrix and a developer/operator can install, scan, repair, resume, inspect a diff, export a patch, and recover from a failed run using the terminal alone.

---

## 16. Operational defaults

- Local CLI and report-only mode are the defaults.
- No source writes unless the user explicitly selects a repair mode and the active policy authorizes a finding.
- One active repair per repository by default to avoid overlapping patches.
- Bounded retry count and hard wall-clock/model/scanner/resource budgets.
- Deny-by-default sandbox network egress.
- Explicit confirmation before GitHub publication; no automatic merge/deploy.
- Strict output/artifact caps and secret redaction.
- Required verification for `verified` status.
- Preserve the user's active worktree and uncommitted changes.
- Dry-run default for cleanup.
- If a critical control is missing (sandbox runtime unavailable for repair, invalid policy, or secrets cannot be redacted safely), refuse unsafe repair and explain why. Report-only scanning may still be possible where safe.

---

## 17. Definition of production-ready

The CLI may be called production-ready only for the explicitly documented support matrix when:

- It installs and runs on each supported OS from a clean environment.
- Normal, verbose, quiet, JSON and CI/non-interactive usage are tested.
- Local scans do not alter a user's active worktree.
- A selected GitHub repo/ref is tied to an exact base SHA, with least-privilege publication behavior.
- Real scanners run through controlled adapters and failures are not misrepresented as no findings.
- Findings are normalized, deduplicated and backed by immutable evidence/artifact checksums.
- Repairs are isolated, bounded, policy-controlled and independently verified.
- Untrusted repository execution cannot access host credentials or private AutoFix state.
- Prompt injection cannot change policy or grant tools/permissions.
- Runs are durable and safely resumable after interruption.
- Retries, deadlines, cancellation, quotas and cleanup are enforced.
- Logs, reports, terminal output and model requests follow secret/data-sharing policies.
- Every external side effect and repair state transition is auditable.
- User data/state survives supported upgrades and backup restore has been exercised.
- A known-issue corpus demonstrates actual capability and failure behavior.
- Documentation lists actual supported languages, scanners, limitations, commands, exit codes and recovery procedures.
- No feature reports “all vulnerabilities fixed” unless the precise bounded condition is described; never claim the repository is completely bug-free or secure.

Production readiness applies only to the tested configuration and declared project/tool matrix, not every arbitrary repository.

---

## 18. Required repository deliverables

```text
autofix-os/
├── autofix_os/
│   ├── cli/
│   ├── application/
│   ├── domain/
│   ├── repository/
│   ├── discovery/
│   ├── scanners/
│   ├── findings/
│   ├── diagnosis/
│   ├── planning/
│   ├── patching/
│   ├── verification/
│   ├── policy/
│   ├── orchestration/
│   ├── sandbox/
│   ├── llm/
│   ├── github/
│   ├── persistence/
│   ├── artifacts/
│   ├── audit/
│   ├── telemetry/
│   └── config/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── system/
│   ├── e2e/
│   ├── security/
│   └── fixtures/
├── docs/
│   ├── architecture.md
│   ├── threat-model.md
│   ├── cli-reference.md
│   ├── security.md
│   ├── operations.md
│   ├── backup-restore.md
│   └── supported-matrix.md
├── scripts/
├── .github/workflows/
├── .gitignore
├── pyproject.toml
├── lockfile
├── README.md
├── SECURITY.md
├── CONTRIBUTING.md
├── CHANGELOG.md
└── LICENSE
```

Include a user-facing README with tested installation steps, prerequisite matrix, first-run walkthrough, CLI examples, configuration, supported scanners/languages, data-sharing explanation, security model, limitations, backup/restore and troubleshooting. Keep documentation synchronized with real behavior.

---

## 19. Instructions to the coding agent implementing this specification

1. Inspect the actual repository before editing; report its language, structure, tests, current Git state and existing implementation. Preserve the user's work.
2. Build the CLI-first product. Do not add a web dashboard or require an HTTP API for the initial release.
3. Begin with the Phase 0 acceptance gate; then implement in small end-to-end vertical slices.
4. Do not add placeholders that return fake findings, fake successful repairs, or fabricated test results.
5. Do not claim commands, scanners, sandboxing, GitHub publication, or OS packaging work unless they were run and tested.
6. Pin dependencies in the project's lockfile and justify new runtime dependencies.
7. Keep CLI command handlers thin and put business rules in testable services/domain modules.
8. Run formatting, linting, type checks, unit/integration tests and the relevant real scanner/e2e checks; report the exact commands and results.
9. If a provider credential, Docker runtime, GitHub auth, or external tool is unavailable, implement a truthful diagnostic and deterministic tests; document the blocked acceptance gate without faking it.
10. Never let the LLM make policy decisions, inspect host secrets, execute arbitrary host commands, or accept its own patch without independent verification.
11. Do not publish branches, create pull requests, merge code, deploy code, or mutate a user's current working tree without the corresponding explicit authorization.
12. At the end of each phase, provide: implemented behavior, changed files, commands executed, actual test results, known gaps, security implications, and the next acceptance gate.

The objective is a terminal-native engineering tool that does real analysis and makes verified repairs—not a chat wrapper, a mock scanner, or a dashboard demo.

---

## 20. Reference documentation

Check current official documentation and supported versions during implementation. These references are starting points; verify compatibility and pin versions for release.

- Typer: <https://typer.tiangolo.com/>
- Click: <https://click.palletsprojects.com/>
- Rich: <https://rich.readthedocs.io/>
- Textual (optional TUI): <https://textual.textualize.io/>
- Python packaging: <https://packaging.python.org/>
- platformdirs: <https://platformdirs.readthedocs.io/>
- SQLite: <https://www.sqlite.org/docs.html>
- Git: <https://git-scm.com/doc>
- Docker security: <https://docs.docker.com/engine/security/>
- GitHub CLI: <https://cli.github.com/manual/>
- GitHub Apps: <https://docs.github.com/en/apps/creating-github-apps>
- Semgrep: <https://semgrep.dev/docs/>
- CodeQL: <https://codeql.github.com/docs/>
- OSV-Scanner: <https://google.github.io/osv-scanner/>
- Gitleaks: <https://github.com/gitleaks/gitleaks>
- Trivy: <https://trivy.dev/latest/>
