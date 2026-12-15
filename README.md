# CodeMend

**Detect. Repair. Verify.**

**Terminal-first, local-first code analysis and independently verified repair.**

CodeMend is a command-line tool that scans a repository for defects,
vulnerabilities and secrets, records what it found in a durable local state
store, and - in repair modes - attempts a bounded, policy-controlled fix inside
a disposable Git worktree. There is no server and no browser UI: the product is
the command, its output, its exit codes, and the state it keeps.

> **CodeMend audits a repository, prioritizes evidence-backed findings, and
> can prepare candidate fixes in an isolated workspace. It verifies proposed
> changes using configured checks and provides a reviewable report. It does not
> guarantee detection of every defect, and it will not push, merge, deploy, or
> perform destructive operations without explicit authorization.**

The canonical command is `codemend`. The legacy `repofix` and `autofix` commands remain aliases. Existing configuration, environment variables and local state paths retain their original identifiers for compatibility.

This README describes what the code **actually does today**. Where a capability
is incomplete, it says so next to the feature because spec section 19 item 5
forbids claiming that a command, scanner, sandbox, or publication step works
unless it was run and tested.

> **Project status: phased implementation, not yet production-ready.** The
> validated Python scanner matrix, durable SQLite state, isolated worktrees, an
> independent verification gate, real GitHub publication (tested against a local
> bare remote), a real OpenAI-compatible provider, backups and process-tree
> termination are implemented. Repository tests, `py_compile` and the
> patch-generation tools run through one execution seam: a disposable Docker
> container by default, or the host under the explicit trusted-local `process`
> runtime. The container path was proven on the machine this was built on: the
> image was built, a real repository suite ran inside it
> (`tests/integration/test_sandbox_container_real.py`,
> `tests/integration/test_sandbox_prove_real.py`), and `codemend sandbox prove`
> exercises the same production path on demand. What that proof does not cover:
> no adversarial escape attempt has been made against the container boundary,
> and the image carries the tool set, not a project's dependencies. Read
> [Limitations and known gaps](#limitations-and-known-gaps) before using it on
> anything you care about.

---

## Contents

- [Install](#install)
- [Prerequisites](#prerequisites)
- [First run](#first-run)
- [What a scan does](#what-a-scan-does)
- [Repair and independent verification](#repair-and-independent-verification)
- [Supported scanners and languages](#supported-scanners-and-languages)
- [Data sharing and LLM providers](#data-sharing-and-llm-providers)
- [GitHub publication](#github-publication)
- [Security model](#security-model)
- [Limitations and known gaps](#limitations-and-known-gaps)
- [Backup and restore](#backup-and-restore)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [Legacy web code (unsupported)](#legacy-web-code-unsupported)
- [License](#license)

---

## Install

Requires **Python 3.11 or newer** and **Git**.

Normal CLI installation does not install the unsupported legacy web stack:

```bash
python -m pip install .
```

Release artifacts (sdist and wheel) are built and verified by
`.github/workflows/release.yml` and published to PyPI through OIDC trusted
publishing after the protected `pypi` environment approves. See
[`docs/release.md`](docs/release.md) for the release flow, verification commands
and rollback procedure.

> The checked-in hash-locked runtime (`lockfile`) now resolves only the
> terminal-first dependency set and contains no FastAPI/Uvicorn/Starlette web
> packages. The locked-install CI gate verifies this and fails closed if the
> legacy web stack reappears in the runtime lock.

For contributors and the full repository test suite:

```bash
python -m pip install -e ".[dev]"
```

The `[dev]` extra includes pytest, Ruff, mypy, and the legacy web dependencies
required by existing API/dashboard tests. To inspect or maintain the unsupported
web code without installing the rest of the development tools, install the
explicit extra:

```bash
python -m pip install ".[legacy-web]"
```

Any of these installations provides the `codemend` console script (with the
legacy `autofix` and `repofix` aliases), declared in `pyproject.toml` as:

```toml
[project.scripts]
codemend = "autofix_os.cli.main:main"
```

Without an install, run the module directly:

```bash
# Windows PowerShell
$env:PYTHONPATH = "src"
python -m autofix_os.cli.main --help

# POSIX
PYTHONPATH=src python -m autofix_os.cli.main --help
```

Verify the install:

```text
$ codemend version
CodeMend version 0.1.0
```

---

## Prerequisites

| Component | Required? | Notes |
|---|---|---|
| Python 3.11+ | **Required** | `doctor` fails below 3.11 |
| Git | **Required** | Base SHA capture, worktrees, apply and publication |
| Scanner binaries | **Required for the validated matrix** | `ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets`; a missing scanner is exit `4`, never clean |
| Docker | Required for the default `sandbox.runtime = "docker"` | The CLI, a running daemon and the configured image must all be present, or repair refuses before any side effect. `process` is an explicit trusted-local opt-in |
| GitHub CLI (`gh`) | Optional | Only for `codemend github ...`; auth is owned by `gh` |
| LLM provider | Optional | No model by default (`none`); `openai`, `custom` and `ollama` require consent; `mock` is an explicit opt-in for tests |

The authoritative matrix is in
[`docs/supported-matrix.md`](docs/supported-matrix.md).

---

## First run

```bash
# 1. Check prerequisites. Exit non-zero when a required control is unavailable.
codemend doctor

# 2. Create config, directories and the SQLite schema.
codemend init

# 3. See where state lives.
codemend config show --paths

# 4. Report-only scan of the current repository (never modifies files).
codemend scan .

# 5. Inspect the run.
codemend runs --limit 10
codemend status <RUN_ID>
codemend findings <RUN_ID> --severity high
codemend findings <RUN_ID> --evidence

# 6. Inspect stored audit events (or stream new ones).
codemend logs <RUN_ID>
codemend logs <RUN_ID> --follow
```

`scan` prints a run ID and a summary, and exits `3` if a finding met the
configured severity threshold (default `high`), `4` if a required scanner
failed, timed out or was missing, and `0` otherwise. A scanner that is not
applicable is `unsupported`: it is a gap, not a pass. Exit `0` does **not**
mean the repository is secure or bug-free.

### Repairing a finding

```bash
# The default docker runtime must be usable (CLI, daemon, image) or repair
# refuses before touching anything. That runs tests, py_compile and patch tools
# in a disposable container. For a TRUSTED local repository only, you can
# explicitly accept host execution instead:
#   [sandbox]
#   runtime = "process"

codemend repair <RUN_ID> --finding <FINDING_ID>
codemend verify <RUN_ID>                 # independent re-check from persisted state
codemend diff <RUN_ID> --finding <FINDING_ID>

# Export the stored patch. This does not re-run verification, so the file
# may be unverified. `apply` is the command that enforces verification: it
# refuses unless persisted evidence says the patch was verified.
codemend export patch <RUN_ID> --output fix.patch
codemend apply <RUN_ID> --branch autofix/fix-<FINDING_ID> --approver <you>
```

`apply` records an approval for the exact patch digest (the same SHA-256 the
verifier uses for patch integrity) and refuses when an approved digest no longer
matches the patch being applied; `--approver <id>` (or `$AUTOFIX_APPROVER`) records
who accepted it. A run's audit trail is durable: one `plans` row per plan version
(a replan appends version+1 with its reason and never deletes the failed plan),
one `approvals` row per decision, and one `commands` row per non-scanner
subprocess (argv as a JSON list, bounded redacted output).

Repair eligibility is constrained by policy: `allowed_repair_categories`
defaults to `code_quality`, `lint`, `formatting`, `type_error`; confidence must
be `high`; and categories such as `auth`, `crypto`, `secrets`, `migration`,
`ci`, `deploy` and `infra` are treated as high risk and are not auto-repaired.
`codemend run --mode autofix` attempts only policy-eligible findings, at most
`resources.total_findings_cap` per run.

Every command is documented in [`docs/cli-reference.md`](docs/cli-reference.md).

---

## The CodeMend command contract

The proposal in [`CodeMend.md`](CodeMend.md) names a command contract. It is
implemented and additive - the older commands still work.

```bash
# Read-only audit under a named profile
codemend audit . --profile production

# What would be repaired, in what order, at what risk tier
codemend plan latest

# Generate candidate patches in an isolated worktree (nothing is accepted)
codemend fix . --mode assist --max-attempts 3 --time-budget 30m

# Inspect, re-verify, and accept explicitly
codemend diff latest
codemend verify latest
codemend accept latest --branch repofix/fix-2026-10-20 --yes

# Or reject the candidate
codemend reject latest

# Reports: markdown, json and SARIF
codemend report latest --format markdown

# History and retention
codemend history
codemend purge --dry-run

# Remote repository, without any remote write
codemend github audit owner/repository --ref main
codemend github fix owner/repository --ref main
codemend github pr latest --base main          # preview only
```

Modes are `audit` (read-only), `assist` (candidates, no acceptance),
`safe-auto` (unattended acceptance of R0/R1 repairs only) and `security`.
The global options `--config`, `--provider`, `--model`, `--no-model`,
`--offline`, `--yes` and `--json` apply to every command.

See [`docs/cli-reference.md`](docs/cli-reference.md) for the full surface and
[`docs/policy-reference.md`](docs/policy-reference.md) for the effective
policy, the risk tiers and the approval gates.

---

## What a scan does

1. Resolves the target path and reads Git status; captures the exact base commit
   SHA (all zeros for a non-Git directory in `report` mode).
2. Creates or reuses the `Repository` row and creates an `AnalysisRun` with
   status `running` and the SHA-256 of the effective, secrets-redacted policy;
   a `scan_started` audit event is recorded.
3. Runs each enabled scanner adapter through the validated matrix. Each adapter
   returns `completed`, `not_installed`, `unsupported`, `skipped`, `timed_out`
   or `failed`.
4. Stores redacted raw scanner output as an artifact with a SHA-256 checksum and
   records a `ScannerExecution` row.
5. Normalizes findings, preserves every source observation as
   `FindingEvidence`, and deduplicates by stable fingerprint without losing
   provenance.
6. Computes the exit code from the policy threshold and scanner failures,
   records `scan_completed`, and prints a summary.

Findings land in SQLite and are inspectable with `codemend runs`, `status`,
`findings`, `logs`, `report`, and `diff`.

---

## Repair and independent verification

A repair is **not** "verified" because a model or the repair process says so.
`VerificationEngine` (`src/autofix_os/verification/engine.py`):

1. loads the persisted patch and re-checks its SHA-256;
2. checks that the recorded base commit is still the repository HEAD;
3. creates a **fresh** AutoFix-owned worktree at the base commit;
4. applies the patch with `git apply --check` and `git apply`;
5. enforces the diff policy (file/line limits, protected paths, symlinks,
   unexpected files, whitespace errors); deleting tests, CI workflows,
   `SECURITY.md`, `.autofix.toml`, lint/type configuration or
   `.pre-commit-config.yaml` is always refused, and modifying them is refused
   too: the test-runner configurations and the pytest-shadowing files are a
   floor that `policy.forbid_protected_path_edits` (default true) can only
   tighten for the operator's own `policy.protected_paths`;
6. compiles changed Python files;
7. runs the repository's existing tests on the pristine base commit *and* on
   the candidate when present, classifies the outcome per test id, and names
   pre-existing failures instead of failing the gate on them; records a
   required `inconclusive` check when a behavioral repair has no tests or the
   baseline cannot run;
8. rescans with the originating scanner and with a secret scanner;
9. rejects newly introduced high/critical findings;
10. records every check and a checksummed verification-report artifact;
11. only then may the attempt become `verified`.

Required checks that are skipped or inconclusive can never yield `verified`.
Three further integrity rules hold: an originating rule that reappears after
the patch is rejected unless it is *less frequent* than the recorded baseline
(moving the same rule into another file is not a fix); an unknown id in
`scanners.enabled` makes the new-findings check `inconclusive`, never
`not_applicable`; and a task already in a terminal state (`cancelled`,
`timed_out`) is not forced out of it by a later verification outcome.
`codemend verify` re-runs this gate from persisted state alone; it is not a
prettier `diff` viewer.

The user's active working tree is never edited. Patch export only writes the
stored diff; `apply` materialises it on a new explicit branch and refuses to
overwrite an existing branch or a dirty worktree.

A rejected candidate is not discarded. When attempt budget remains, the run-level
walk records `rejected -> replan -> plan` and adds a second `plans` row whose
`replan_reason` names the failed attempt; the rejected attempt, its verification
checks and the first plan stay. Patch generation in the repair flow is
deterministic `ruff`, so a replan is recorded rather than re-executed against the
same evidence.

---

## Supported scanners and languages

Twelve adapters are registered. The validated default matrix is the five
Python tools below; the rest are registered as experimental and run only when
named in `scanners.enabled`.

| Adapter | Registry name | Category | Default matrix |
|---|---|---|---|
| Ruff | `ruff` | Lint / static analysis | Yes |
| mypy | `mypy` | Type checking | Yes |
| Bandit | `bandit` | Python security | Yes |
| pip-audit | `pip-audit` | Dependency vulnerabilities | Yes |
| detect-secrets | `detect-secrets` | Secrets | Yes |
| Secrets (regex) | `secrets-regex` | Secrets | No (experimental) |
| Semgrep | `semgrep` | Static analysis | No (experimental) |
| OSV-Scanner | `osv-scanner` | Dependency vulnerabilities | No (experimental) |
| Gitleaks | `gitleaks` | Secrets | No (experimental) |
| Checkov | `checkov` | Infrastructure as code | No (experimental) |
| Trivy | `trivy` | Dependencies / misconfiguration | No (experimental) |
| pyright | `pyright` | Type checking | No (experimental) |

The matrix parsers were validated end-to-end against the real installed
binaries in `tests/integration/test_phase2_real_scanners.py` (seeded defects,
clean fixture, unsupported project, missing tool, timeout, evidence checksums
and immutable scan tree). The experimental adapters have parser unit tests but
are not part of the validated matrix.

Language *detection* covers Python, JavaScript, TypeScript, Java, Kotlin, Go,
Rust, C#, Ruby, PHP, C and C++. Language *analysis* depends on the enabled
adapters; only Python has a validated multi-tool matrix - see
[`docs/supported-matrix.md`](docs/supported-matrix.md#language-support).

---

## Data sharing and LLM providers

CodeMend ships three LLM modes:

- **`none` (default)** - no model is contacted. Scanning, the deterministic
  fixers and the verification gate work fully without a model, and a repair that
  no deterministic fixer can cover ends `unresolved` with a named reason (exit
  code `5`) instead of being patched. `--no-model` selects this mode for a run.
- **`mock` (explicit opt-in)** - `MockLLMProvider` returns deterministic canned
  diagnosis and plan objects. No network, no API key, no consent. It is never the
  default and never a silent fallback, so a run can never mistake a canned answer
  for a model's.
- **OpenAI-compatible HTTP providers** - `openai`, `custom` and `ollama` use
  `OpenAICompatibleProvider` (`src/autofix_os/llm/openai_compat.py`), which
  calls `POST {endpoint}/chat/completions` with `temperature: 0` and JSON-mode
  responses. `anthropic` is explicitly unsupported and fails at build time.

```toml
[llm]
provider = "openai"          # none | openai | custom | ollama | mock (tests only)
model = "gpt-4o-mini"
endpoint = "https://api.openai.com/v1"  # optional for openai/ollama, required for custom
api_key = "..."              # or AUTOFIX_LLM_API_KEY / OPENAI_API_KEY
request_timeout_seconds = 60
token_budget_per_run = 100000
data_sharing_consent = true  # mandatory for every provider that talks to a network
```

Safety and limits:

- `build_llm_provider(config)` raises `PolicyViolationError` (exit 3) when a
  non-mock provider is configured without consent, before any network call. It
  never silently falls back to the mock provider.
- Prompts and context are redacted with the existing redactors; excluded paths
  are honoured before anything is sent.
- Responses are byte-bounded, retried zero times by default, and validated
  against `DiagnosisReport` / `RepairPlan`. 401/403 -> `AuthenticationError`
  (exit 7); 429/5xx -> `ProviderFailureError` (exit 7); timeout ->
  `ProviderTimeoutError`; malformed output -> `MalformedResponseError`.
- Provider metadata exposes only provider, model, endpoint, latency and token
  counts - never prompts or API keys.
- **No repository content is sent anywhere unless an operator configures a real
  provider and sets `data_sharing_consent = true`.**

Full contract and residual gaps: [`docs/llm.md`](docs/llm.md).

---

## GitHub publication

```bash
codemend github auth status
codemend github repos
codemend github scan OWNER/REPO --ref main --mode report
codemend github publish RUN_ID --draft-pr
```

`github publish` now performs a real publication after all gates pass:

1. the repair attempt must be `verified`, with a verified patch artifact;
2. the base SHA must be exact and match the patch/attempt base;
3. the destination must be a dedicated `autofix/...` branch, never the
   default/protected branch;
4. `github.enabled` must be true and the repository must be in
   `github.allowed_repositories` when that allowlist is non-empty;
5. the verified patch is materialized in an isolated AutoFix-owned clone;
6. only that branch is pushed, without force;
7. `gh pr create` opens one draft PR with base SHA, changed files, verification
   matrix, checks not run and residual risk.

It never merges, deploys, force-pushes, reads a token, or prints one. Durable
idempotency plus `gh pr list` prevent duplicate PRs. The code is tested against
a local bare `origin` and a fake `gh`; a live github.com publication was not
exercised. Details: [`docs/github.md`](docs/github.md).

---

## Security model

What is implemented and tested:

- **Secret redaction** of config output, logs, artifacts and rendered errors
  (`config/redaction.py`, `security/redaction.py`).
- **Terminal-escape sanitisation** - ANSI sequences and control characters are
  stripped from untrusted text before rendering (`telemetry/logging.py`).
- **Path containment** - absolute paths and `..` traversal are rejected; patch
  tools cannot escape the isolated worktree (`security/path_safety.py`).
- **Subprocess hygiene** - argument arrays (no shell), a positive child-
  environment allowlist (`security/env.py`), bounded output/timeouts, and
  process-tree termination on timeout/cancellation (`scanners/broker.py`).
- **Fail-closed repair sandbox preflight** - `docker` is accepted only when
  the CLI resolves, the daemon answers and the configured image is present;
  otherwise repair refuses before creating a worktree and names the missing
  precondition. Repository tests, `py_compile` and the patch-generation tools
  then run in a disposable container (no network, non-root, read-only root,
  capabilities dropped, mount and env validation). `process` remains an
  explicit trusted-local opt-in and is reported as not being isolation.
- **Independent verification** - the patch producer cannot mark a finding
  fixed; only the verification gate can (`verification/engine.py`).
- **Working-tree safety** - repairs and verification use disposable Git
  worktrees; `apply` targets a new branch and refuses to overwrite one.
- **Repository policy files cannot escalate privileges** - only three
  `[policy]` keys survive the merge; categories are intersected with the
  operator's list and the two audit gates are tighten-only. `scanners.tool_paths`,
  `policy.mode`, the risk/severity bar, and sandbox, LLM, GitHub, resources,
  logging and storage keys are operator-only.
- **Positive child-environment allowlist** - children get 27 named variables
  plus forced `NO_PROXY=*` / `NO_COLOR=1`; `PYTHONPATH`, `AWS_PROFILE`,
  `SSH_AUTH_SOCK`, `GIT_SSH_COMMAND`, `KUBECONFIG` and `DOCKER_CONFIG` are
  dropped (`security/env.py`).
- **Protected-file invariant** - a repair patch cannot modify or delete the
  tests, CI workflows, security policy or lint/type configuration that grade it
  (`verification/engine.py`).
- **Apply requires evidence** - `codemend apply` refuses unless the patch
  artifact and attempt are recorded `verified` and the finding `repaired`.

Read the full detail and gaps in [`docs/security.md`](docs/security.md) and
[`docs/threat-model.md`](docs/threat-model.md). Report vulnerabilities per
[`SECURITY.md`](SECURITY.md).

---

## Limitations and known gaps

This is the honest capability statement. Each item was verified against the
code and tests.

1. **The container path can only judge a repository whose dependencies are in**
   **the image.** The path is implemented and unit-tested: `require_repair_sandbox`
   checks the CLI, daemon and image fail-closed; `VerificationEngine` and `RepairService`
   route tests, `py_compile`, the patch-generation tools and the scanner tools
   through `ContainerExecutor`; and the docker argv (network, user, limits,
   mounts, env) is asserted. The image that carries the tools is built from
   `docker/sandbox-image/Dockerfile` (`autofix-sandbox:scanner-tools`), and a tool
   the image lacks is reported as unavailable, never as clean.
   The path is provable on demand: `codemend sandbox build` builds the image and
   `codemend sandbox prove --repo PATH` runs a repository's own suite inside the
   container through the same preflight and executor the repair uses (exit `0`
   only when it really ran there). It was proven on the machine this was built
   on -- the image was built and the real-container tests ran instead of
   skipping. The image denies network and the root filesystem is read-only, so a
   repository with its own dependencies needs an image that carries them:
   `codemend sandbox build-image --repo PATH` builds a **derived image** from
   the prefetched wheelhouse with `--no-index --find-links --require-hashes`
   and no network, and `codemend sandbox prefetch --repo PATH` fills that
   wheelhouse in a disposable container (the host never fetches a
   dependency). Without them the proof says "the suite could not be
   collected inside the image" rather than reporting a failing suite.
   `runtime = "process"` remains a trusted-local opt-in and is **not** a
   hostile-code boundary.
2. **No live github.com publication was tested.** The push is a real push to a
   local bare remote -- the branch really lands, the push is not forced, the
   default branch is refused and a moved base is refused as stale. Only the `gh`
   CLI boundary is stubbed, so the GitHub API, the PR step and the real `gh`
   behaviour (auth, rate limits, output) remain unproven.
3. **LLM providers are not live-vendor validated.** The transport itself is
   exercised over real HTTP against a loopback OpenAI-compatible server, but no
   vendor account was used. Anthropic is unsupported; JSON mode defaults to
   `json_object` (strict `json_schema` enforcement is opt-in); cost ceilings are
   enforced only for models with a configured price; token accounting
   relies on server-reported usage. Redaction is pattern-based.
4. **Local state is not encrypted.** The SQLite database and artifacts can
   contain source excerpts and patch diffs.
5. **No standalone binary packaging.** Install as a Python package; spec
   section 14.1 forbids claiming standalone packaging until it is tested per OS.
6. **The validated scanner matrix is Python-only.** Other languages are
   detected; only language-agnostic or file-based scanners apply.
7. **Resume is lifecycle plumbing, not a full replay engine.** It records a
   resumed checkpoint and releases/refuses work; it does not re-run a complete
   multi-finding queue automatically.
8. **No dynamic security testing or performance profiling.**
9. **Legacy web code remains in the tree** (see below) and is unsupported.
   It is now **closed by default**: without `AUTOFIX_API_KEY` the API refuses
   every request, and the old "any caller is admin" behaviour only exists
   behind the explicit `AUTOFIX_DEV_AUTH=1` development opt-in.
10. **Multi-user/hosted execution, PostgreSQL, billing and a browser dashboard
    are out of scope.**
11. **Both repair paths are sandboxed (updated).**
    The terminal workflow (`repair`, `fix`, `verify`) goes through
    `RepairService`, and the older `orchestration/repair_executor.py` pipeline -
    reachable from the legacy HTTP API - now routes its repository test run
    through the same `sandbox/executor.py` seam under the same fail-closed
    `require_repair_sandbox` preflight. Both refuse to run repository code when
    the configured runtime is unusable; `process` remains the explicit
    trusted-local opt-in. The legacy web layer itself is still out of scope for
    the terminal-first release.
12. **The CI "real scanner" acceptance gate really runs.** The acceptance step
    opens the network gate (`AUTOFIX_NETWORK_TESTS=1`, which pip-audit needs to
    read an advisory database), marks the gate required
    (`AUTOFIX_PHASE2_REQUIRED=1`), and fails the job when a precondition is
    missing or when any test was skipped - a gate that silently skipped was a
    green run that proved nothing
    (`tests/integration/test_phase2_gate_required.py`).
13. **The container boundary is attacked, and one attack found a real limit.**
    Seventeen real escape attempts run against the real container through the
    production broker, each asserted to have failed
    (`tests/integration/test_sandbox_escape_attempts.py`). What got through:
    the **memory limit is only approximately enforced by Docker Desktop for
    Windows** - 700 MB against a 512 MB limit survived, while a clear overrun
    is killed; the CPU quota holds. A container boundary is not a proof of
    safety: the suite is a regression guard over the vectors it names, and it
    does not cover a malicious image, a kernel-level escape, a compromised
    daemon or the seam's host fallback.
14. **The dependency resolution's network is not restricted.** The resolution
    container reaches whatever the host reaches - measured here: the package
    index, an unrelated host and a raw IP alike - because Docker's bridge has
    no per-host restriction. What bounds it is that the only command it runs
    is the pip invocation we build (our parsed pins, the operator's index,
    `--only-binary=:all:`, so nothing is ever built), that it carries no
    credentials, sees no host filesystem, has a read-only root, runs non-root
    with every capability dropped and is disposable. `sandbox.network =
    "disabled"` refuses the prefetch outright - the only posture with no
    egress at all; an operator who needs the egress bound to one host must
    enforce it outside the container.
15. **The manifest anchors the image, but the wheels are only as good as the
    operator's own lock.** `scanner-versions.toml` records the base image's
    `sha256` digest, the derived image is built `FROM <image>@sha256:...`, a
    moved base is refused, and `codemend doctor` compares the local image's
    digest with the manifest's. The wheels' hashes are the operator's own
    lock: nothing outside this machine signs them.

Also true, and easy to misread: exit code `0` from a scan means "no
policy-defined blocking condition among the scanners that ran". It is not a
statement that the repository is secure or bug-free.

---

## Backup and restore

State lives outside the repository, in a `platformdirs`-resolved data directory:

```bash
codemend config show --paths
```

The SQLite database runs in **WAL mode**, so the database and its WAL/SHM files
belong together. Use the built-in, checksummed backup rather than copying the
live DB file:

```bash
codemend backup create ./backup-2026-10-19
codemend backup restore ./backup-2026-10-19 --force
codemend db check
```

`backup create` uses `VACUUM INTO` for a WAL-consistent snapshot, copies
artifacts, and writes a manifest with SHA-256/size/schema/tool version.
`backup restore` verifies the manifest and every checksum into a temporary
location before atomically replacing live state; a bad backup leaves the
original database intact. `db check` runs SQLite integrity/foreign-key checks,
verifies WAL mode, and re-hashes artifacts. Per-platform paths and the full
restore checklist are in [`docs/backup-restore.md`](docs/backup-restore.md).

---

## Troubleshooting

**`doctor` reports "repair is refused".** The default `sandbox.runtime =
"docker"` is usable only when the CLI resolves, the daemon answers and the
configured image is present; the Sandbox / Repair Execution row names the
missing precondition. Report-only scanning still works. Start Docker and pull
the image, or - for a trusted local repository only - set `sandbox.runtime =
"process"`; that runs tests, the compiler and patch tools on the host and is not
isolation.

**A `RuntimeWarning` about `autofix_os.cli.main` appears when using
`python -m autofix_os.cli.main`.** Harmless `runpy` warning; the command runs.
Prefer the installed `autofix` entry point.

**`doctor` reports a scanner is not found.** That adapter is
`not_installed`; the scan is exit `4` and never clean. Install the tool or
remove its name from `scanners.enabled`.

**Scan exits `3`.** A finding met `policy.failure_severity_threshold` (default
`high`). Inspect with `codemend findings <RUN_ID>` or raise the threshold.

**Scan exits `4`.** At least one required scanner failed, timed out or was
unavailable. Read the printed gaps and the run's `error_summary`.

**`codemend verify` exits `5`.** At least one required check failed or was
inconclusive. Run it without `--json` to see the check table; do not treat the
patch as verified.

**`github publish` is refused.** Read the gate message. Publication requires a
verified attempt, an exact/current base SHA, a dedicated `autofix/...` branch,
and publication enabled for the repository.

**Worktree/artifact directories grow.** Worktrees are removed after each
attempt. `codemend clean` (dry-run by default) removes leftovers and expired
artifacts; add `--no-dry-run` to actually delete.

More operational detail: [`docs/operations.md`](docs/operations.md).

---

## Documentation

| Document | Contents |
|---|---|
| [`docs/supported-matrix.md`](docs/supported-matrix.md) | Exactly what is supported: platforms, Python, scanners, languages, repair |
| [`docs/architecture.md`](docs/architecture.md) | Module map, scan/repair/verification flows |
| [`docs/cli-reference.md`](docs/cli-reference.md) | Every command that exists, its options and implementation status |
| [`docs/operations.md`](docs/operations.md) | Install, doctor, init, config precedence, exit codes, troubleshooting |
| [`docs/security.md`](docs/security.md) | Redaction, sanitisation, path safety, credentials, subprocess safety |
| [`docs/threat-model.md`](docs/threat-model.md) | Assets, trust boundaries, threats, per-threat control status |
| [`docs/backup-restore.md`](docs/backup-restore.md) | State locations, backup, restore, retention |
| [`docs/github.md`](docs/github.md) | Publication gates, idempotency, PR contents, residual risk |
| [`docs/release.md`](docs/release.md) | Packaging verification, trusted-publishing release flow, rollback |
| [`docs/llm.md`](docs/llm.md) | Provider contract, consent, redaction, error mapping, gaps |
| [`SECURITY.md`](SECURITY.md) | How to report a vulnerability and what is in scope |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Dev setup, gate commands, PR expectations |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history and the known-gaps list |

The authoritative specification is `codemend_terminal_production_spec.md` in
the repository root. Where code and spec disagree, this README describes the
code as it is and records the disagreement as a gap.

---

## Legacy web code (unsupported)

An earlier product specification produced a FastAPI web API, an HTML dashboard,
and role-based authorization. That code is still in the tree:

- `src/autofix_os/api/`
- `src/autofix_os/dashboard/`
- `src/autofix_os/auth/`
- `src/autofix_os/main.py` (the FastAPI application object)

The terminal-first specification says not to add a web dashboard or require an
HTTP API for the initial release. The web code is not a supported entry point,
has no security guarantee, and should not receive new work. It has not been
deleted because its removal (and the dependent legacy tests) is a separate
decision.

FastAPI and Uvicorn are optional: normal CLI installation does not install them.
The explicit `legacy-web` extra is provided only for local maintenance or
inspection; it does not make the legacy API a supported or production-hardened
service.

---

## License

MIT. See [`LICENSE`](LICENSE).


## Advisory pull-request review

CodeMend includes an **advisory PR reviewer**, separate from its repair and
publishing pipeline. It combines deterministic changed-line rules with
optional model-backed cross-file candidates; it is not a full AI code reviewer
or independent proof that a change is safe.

From a trusted installation with GitHub CLI authentication:

~~~powershell
codemend review OWNER/REPO 123
codemend review OWNER/REPO 123 --publish
codemend review --local --staged
~~~

The first command is **read-only by default**. The second explicitly publishes
one batched review with inline, non-blocking comments plus a `codemend/review`
check run through the GitHub API. `--json` and `--format sarif` are available
for machine-readable output. `codemend review --local` reviews the working
tree, staged index, or `BASE...HEAD` without network access.

Built-in deterministic rules inspect **added diff lines only**:

- **Python (AST-verified against the exact PR-head file):** `eval`, `exec`,
  shell execution (`subprocess(..., shell=True)`, `os.system`, `os.popen`,
  `asyncio.create_subprocess_shell`), unsafe deserialization (`pickle`, `dill`,
  `marshal`), `yaml.load` without a safe loader, disabled TLS verification,
  `tempfile.mktemp`, and mutable default arguments.
- **JavaScript/TypeScript (narrow direct-sink heuristics):** direct `eval`,
  `new Function`, shell-capable `child_process` calls, `rejectUnauthorized: false`
  or `NODE_TLS_REJECT_UNAUTHORIZED=0`, and `innerHTML`/`outerHTML`/`document.write`
  sinks.

Quoted examples and comments do not count as calls in the Python parse; missing
or unparseable files are marked incomplete. Findings carry a severity
(`low`/`medium`/`high`); `[review].severity_floor` filters them and `[review].block_on`
can make the check fail, while the default stays advisory (`neutral`). Each
comment is anchored to a verified RIGHT line of the exact reviewed commit.
Warnings are heuristic and may be false positives. The reviewer does not
execute PR code, fetch executable artifacts, modify branches, push code,
approve, request changes, or merge pull requests.

Comment bodies include a stable, hash-based finding marker. Existing markers
are read before writing so unchanged findings are not repeatedly posted across
runs. Concurrent third-party writers or spoofed review markers cannot be
fully prevented, and GitHub may reject a comment if a patch becomes
unavailable. Before every POST, the PR head is fetched again and must match
the previously observed SHA. A changed SHA **fails closed**.

Changed files without a usable GitHub patch are reported as **incomplete**;
this is never treated as a clean result. Reviews cap the number of files,
comments, and findings.

### Automatic GitHub Actions reviews

`.github/workflows/pr-review.yml` listens for PR events targeting `main` using
`pull_request_target`. This is intentional: the workflow checks out the
**trusted main branch only** and reads contributed changes through GitHub REST
as untrusted data. It **never checks out or executes contributor code**. The
workflow's token can write PR comments and checks but not repository contents.
All comments are advisory; the workflow is not a required security pass.

Posting is opt-in through the repository variable
`CODEMEND_ENABLE_PR_COMMENTS=true`; without it the workflow is preview-only.
The live path was verified on 2026-12-15 on a smoke PR: the workflow completed,
the `codemend/review` check was created (`neutral`), one batched review and its
inline finding were posted by `github-actions[bot]`.

For manually run reviews, `gh auth login` supplies credentials through the
GitHub CLI's own store. In Actions, the trusted review command forwards
the ephemeral `GH_TOKEN` only to its dedicated `gh` subprocess; other
CodeMend subprocesses retain their existing minimal environment.


### Optional KALDRAX dependency intelligence and model review

PR review supports an optional local dependency graph powered by the
KALDRAX RepositoryIntelligenceAnalyzer. KALDRAX is NOT downloaded or used by
the GitHub Actions workflow. Install it from a trusted local source into
the same Python environment if you wish to enable this feature.

Provide a clean local Git checkout pinned to the PR base SHA:

~~~powershell
git worktree add --detach C:\review-base <EXACT_PR_BASE_SHA>
repofix github review OWNER/REPO 123 --context-root C:\review-base
repofix github review OWNER/REPO 123 --context-root C:\review-base --model-review
~~~

The first review uses KALDRAX's import graph to report impacted components,
caller context, and relevant tests, without invoking a model. The final
command requires an explicitly configured real provider and
llm.data_sharing_consent=true. None/mock providers are refused.
Provider token, timeout, cost, and sanitization restrictions still apply.
Source snippets are bounded and filtered using the existing sharing policy;
no provider request occurs unless the user opts in.

The context checkout must match the exact PR base SHA and have no tracked
or untracked changes. This workflow does not check out or execute contributor
PR code, automatically install dependencies, or run arbitrary build scripts.
Unverifiable context fails closed. KALDRAX itself is optional, not bundled.

For model-backed analysis, the model selects two source locations: an added PR line and an affected file caller site. CodeMend independently retrieves the quoted source and verifies one of two narrowly supported Python AST contract patterns. Wrong or unsupported proposals fail closed; static contract evidence is not proof of runtime execution.

**Model findings are always preview-only**, even with --publish. They do
not create GitHub comments, block checks, approve, or merge PRs. The automatic
PR-event workflow continues to run the original bounded deterministic checks.
See docs/llm.md to configure providers, budgets, and consent.

Current limitations: one local Qwen synthetic acceptance passed the AST verifier, while LFM3 failed its response contract. No broad real-world model accuracy is claimed. Cross-file review remains opt-in and needs a trusted checkout and KALDRAX. See docs/pr_review_benchmarks_20261126.md.


### Genuine historical PR regression benchmark (experimental)

The independent issue-family benchmark in
[docs/pr_review_historical_v1.md](docs/pr_review_historical_v1.md) uses
five actual merged public PRs with pinned base/head SHAs, documented
issue evidence and three issue-specific mitigations. The benchmark
runs read-only and only allows closed/merged PR inspection via an
explicit historical mode; the ordinary reviewer still requires an
open PR. No historical repository code is executed and no review
comments are published. Current result: two known regressions
outside reviewer coverage, three controls unscored, and no local
model calls reached. The benchmark reports missing coverage rather
than making unsupported precision or recall claims.


### Manual cross-repository behavior replay (experimental)

An optional, **off-by-default** Docker replay runner can apply the *same
preapproved, digest-checked Python probe* to clean, pinned before/after Git
snapshots. The before snapshot must pass, and the changed snapshot must
return the exact expected regression code before behavior is called observed.
No model-driven scripts or contributed PR code run on the Windows host.
KALDRAX's separate draft cross-repository analyzer can identify external
caller candidates; it does not prove receiver types or execution effects.
The combined historical Click #2796 / Typer research produced a genuine,
narrow Click behavior reproduction (baseline exit 0, changed exit 20), with
zero GitHub comments. See
[docs/isolated_behavior_replay.md](docs/isolated_behavior_replay.md) for
evidence, limitations, Docker isolation caveats and manual reproduction.
Automatic invocation and model-generated publishing remain disabled.


### Staged read-only code review evidence orchestration (experimental)

The cross-repository benchmark now runs through an explicit five-stage
coordinator: exact-SHA clean Git checkout admission, PEP 440/508 declared
dependency-version comparison, KALDRAX downstream AST call discovery,
optional SHA256-approved before/after Docker probe, and an evidence ledger
with missing requirements. Code is inspected as data. By default no
Docker, hosted model or GitHub write occurs. A dependency range that
permits a version **does not prove application compatibility**.

The existing Click PR #2796 / Typer historical example now demonstrates
the distinct version-range, downstream call and provider behavior evidence,
while explicitly leaving Typer runtime failure unverified. For the manual
invocation, supported metadata, result schema, and safety boundaries, see
[docs/read_only_review_orchestration.md](docs/read_only_review_orchestration.md).
Automatic model-generated comments and unknown-PR execution remain disabled.
