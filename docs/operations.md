# Operations

How to install, initialise, verify, run, configure, upgrade and troubleshoot
CodeMend.

CodeMend is a **terminal-first, local-first** CLI. It does not require a
browser, a web server, PostgreSQL or Redis.

> **How this document was verified.** Every command, flag, default, path and
> exit code below was checked against the code and re-run on Windows with
> Python 3.11.9 during Phase 7. The audit, including the claims that were found
> stale and corrected, is recorded in
> [`testing/phase7_docs_verification.md`](testing/phase7_docs_verification.md).
> Statements about Linux/macOS paths, about concurrency, and about anything that
> was not actually executed are labelled as inferred or unexercised.
>
> **Lifecycle/operations slice (added later).** `codemend backup create`,
> `codemend backup restore`, `codemend db check`, `codemend logs --follow`, and
> broker process-tree termination were added and tested after that Phase 7 pass.
> The sections below state what `tests/unit/test_backup_restore.py`,
> `test_logs_follow.py`, and `test_process_tree.py` actually exercise, including
> platform gaps.

---

## Install

Requirements: **Python 3.11+** and **Git** on `PATH`. Docker is optional for
scanning and required for the default `sandbox.runtime = "docker"` repair path;
the GitHub CLI is optional. See [`supported-matrix.md`](supported-matrix.md).

```bash
python -m pip install -e ".[dev]"
```

`.[dev]` adds the test/lint/type tooling. The validated scanner matrix is made
of **external executables**, and `.[dev]` alone does not install all of them:
`ruff` and `mypy` arrive with `.[dev]`, but `bandit`, `pip-audit` and
`detect-secrets` do not. Use:

```bash
# Adds bandit, pip-audit and detect-secrets.
python -m pip install -e ".[dev,scanners]"

# Same thing, named after the acceptance gate it reproduces.
python -m pip install -e ".[phase2]"
```

For a runtime-only install, drop the extras:

```bash
python -m pip install -e .
```

Either way this installs the `autofix` console script, declared in
`pyproject.toml` as `autofix = "autofix_os.cli.main:main"`. It is the same entry
point as `python -m autofix_os.cli.main`.

```bash
codemend version
# CodeMend version 0.1.0
```

If the console script is not on `PATH`, run the module instead:

```bash
# Windows PowerShell
$env:PYTHONPATH = "src"
python -m autofix_os.cli.main version

# POSIX
PYTHONPATH=src python -m autofix_os.cli.main version
```

## Initialise

`init` creates the config directory, the data/artifacts/worktrees directories,
writes a default `config.toml` and creates the SQLite schema.

```bash
codemend init          # does not overwrite an existing config.toml
codemend init --force  # overwrite it
```

The generated `[scanners] enabled` list is built from the validated matrix
(`SUPPORTED_SCANNER_IDS`), so a fresh install selects exactly
`ruff`, `mypy`, `bandit`, `pip-audit` and `detect-secrets`, and writes
`optional = []`. A `config.toml` written by an earlier release is **not**
rewritten unless you pass `--force`; see [Scanner selection](#scanner-selection).

## Verify the environment: `doctor`

```bash
codemend doctor
```

`doctor` runs these checks: Python version, Git, the repair-execution sandbox,
**one row per registered scanner**, GitHub CLI (`gh`), the config directory,
the state database, and the LLM provider. Each check carries a `category`, `name`,
`status` (`ok` / `warning` / `error` / `skipped`), `message`, `details` and
`remediation`.

**Exit code:** `0` when no check has status `error`; `4` when any check has
status `error`. Warnings and `skipped` checks never change the exit code.

### Required versus optional scanners

A scanner row is `[FAIL]` (status `error`, exit `4`) when the scanner is
**required**, meaning either:

- it is one of the validated matrix scanners
  (`ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets`), or
- it is named in `scanners.enabled` and is not listed in `scanners.optional`.

Every other registered scanner is experimental or optional and is reported as
`[WARN]`. Each row's `details` string carries `tier`, `installed`, `version`,
`required_by_default`, `required_for_run`, `requires_network`, `executable` and
`category`, so the reason for a failure is always visible.

A missing **required** scanner is deliberately an error rather than a warning:
a scan that silently ran without it would not be the scan you asked for.

### Example output

Reformatted from a real `codemend doctor` run on Windows, with the Sandbox row
updated to its current wording. `status` is verbatim; `message` is verbatim
except where elided with `...` (filesystem paths) or replaced by a placeholder
(`<account>` for the GitHub username, `<user>` and `<db path>` in the storage
rows). The long `details` field is omitted.
`[PASS]` = `ok`, `[WARN]` = `warning`, `[FAIL]` = `error`.

```text
| Category        | Component                             | Status | Message |
|-----------------+---------------------------------------+--------+---------|
| Runtime         | Python                                | [PASS] | Python 3.11.9 (C:\...\python.exe) |
| Version Control | Git                                   | [PASS] | git version 2.55.0.windows.3 |
| Sandbox         | Repair Execution                      | [FAIL] | sandbox.runtime=docker is not usable: The Docker daemon is not responding. |
| Scanners        | Ruff (ruff)                           | [PASS] | available (ruff 0.17.0) |
| Scanners        | mypy (mypy)                           | [PASS] | available (mypy 2.4.0 (compiled: yes)) |
| Scanners        | Bandit (bandit)                       | [PASS] | available (bandit.EXE 1.9.4) |
| Scanners        | pip-audit (pip-audit)                 | [PASS] | available (pip-audit 2.10.1) |
| Scanners        | detect-secrets (detect-secrets)       | [PASS] | available (1.5.0) |
| Scanners        | Regex secrets scanner (secrets-regex) | [PASS] | available (builtin) |
| Scanners        | Semgrep (semgrep)                     | [FAIL] | Semgrep (semgrep) not found in PATH |
| Scanners        | Gitleaks (gitleaks)                   | [FAIL] | Gitleaks (gitleaks) not found in PATH |
| Scanners        | Trivy (trivy)                         | [WARN] | Trivy (trivy) not found in PATH |
| Scanners        | Checkov (checkov)                     | [WARN] | Checkov (checkov) not found in PATH |
| Scanners        | Pyright (pyright)                     | [WARN] | Pyright (pyright) not found in PATH |
| Scanners        | OSV-Scanner (osv-scanner)             | [FAIL] | OSV-Scanner (osv-scanner) not found in PATH |
| GitHub          | GitHub CLI (gh)                       | [PASS] | ✓ Logged in to github.com account <account> (keyring) |
| Storage         | Config Directory                      | [PASS] | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS |
| Storage         | State Database (SQLite WAL)           | [PASS] | <db path> (journal_mode=wal) |
| AI Provider     | LLM Provider                          | [PASS] | No model is contacted (llm.provider = none) |
```

Three things to read carefully in that capture:

- **Semgrep, Gitleaks and OSV-Scanner are `[FAIL]` here because of the active
  `config.toml`, not because of the validated matrix.** That machine still has
  the `scanners.enabled` list written by an older release
  (`["ruff", "bandit", "gitleaks", "osv", "semgrep"]`), which makes those three
  required. With the current default config the same host reports them as
  warnings. This is why `doctor` exits `4` on that machine.
- `[PASS] AI Provider / LLM Provider` reflects the **no-model** provider
  (`llm.provider = "none"`): no provider is contacted and no model output is
  fabricated. It does not mean a real model is configured. Set
  `llm.provider = "openai"` (any
  OpenAI-compatible endpoint), a key, an endpoint and
  `llm.data_sharing_consent = true` to use a real provider; see
  [`llm.md`](llm.md). Without consent the provider refuses to run. `mock` is
  the explicit test double, not the default.
- The Sandbox / Repair Execution row is what repair actually depends on.
  With `sandbox.runtime = "docker"` (the default) it is `[FAIL]` unless the CLI
  resolves, the daemon answers and the configured image is present; in that case
  `repair`, `verify` and `run --mode propose|autofix` refuse to start. Scanning
  still works. Set `sandbox.runtime = "process"` only to accept trusted-local
  execution.

Note that the **`Storage` check does not create or validate the schema.** It
opens the database file, sets and reads back `PRAGMA journal_mode=WAL`, and
reports the result. See
[Upgrade, schema migration and rollback](#upgrade-schema-migration-and-rollback).

Use `autofix --json doctor` for machine-readable output (global `--json` comes
**before** the command).

### Build the sandbox image and prove the container path

The `Sandbox / Repair Execution` row above says the runtime *can* be honoured.
This is how you turn that into evidence:

```bash
# 1. Build the image once (the default sandbox.docker_image).
codemend sandbox build

# 2. Prove the container path: the repository's own test suite runs inside
#    the container, through the same preflight and executor the repair uses.
codemend sandbox prove --repo /path/to/some/repository
```

`codemend sandbox build` runs `docker build` over
`docker/sandbox-image/Dockerfile` and produces `autofix-sandbox:scanner-tools`
(the configured `sandbox.docker_image`; `--image` overrides it). A missing
docker CLI or an unreachable daemon is a **named failure with exit `9`**, not a
silent success, and there is no fallback that "builds" the image on the host.

`codemend sandbox prove` runs a repository's test suite inside the container and
reports the image, the runtime, the command, the suite's exit code and the
verdict. Exit `0` means the suite really ran inside the container and passed;
exit `5` means the suite ran and failed (a failing suite, not a tooling
error); exit `4` means the suite could not even be collected in the image;
exit `9` means the runtime could not be honoured.

**What the container can judge.** The suite runs *in the image*, so the image
must already carry that repository's test dependencies. The default image
denies the network and its root filesystem is read-only, so a project that
needs its own dependencies (a database driver, an SDK, a fixture package)
cannot be judged by it: the suite fails to collect, and the proof reports that
the suite could not be collected instead of calling it a failing suite. Such a
project needs an image that carries its dependencies, or an explicit prefetch
step before the proof and before the repair.

**What the skip means.** On a host without a Docker daemon the container path
cannot be exercised: `prove` exits `9`, and the integration test that runs the
same proof is *skipped with that reason* rather than passed. Until the proof
has been run on the host that does the work, the container path is unproven
there — the limitation is a missing step, not an open question.

### Tool versions: one manifest, two runtimes

The scanner tool versions live in **one** file: `scanner-versions.toml` at the
repository root. A tool's version is part of its behaviour — the same
repository scanned by ruff 0.17.0 and by ruff 0.17.1 produced a different
finding set — so a scan must not depend on which runtime produced it.

- The sandbox image installs exactly those versions (they are passed to
  `docker build` as build arguments), so the image is reproducible.
- `codemend sandbox build` reads each tool's version back out of the image it
  built and compares it with the manifest. A mismatch is a **named failure**
  (exit `9`), never a silent "Built sandbox image".
- `codemend doctor` compares the **host's** tools with the manifest. A mismatch
  is a warning that names the tool, both versions and the exact command that
  fixes it (`pip install ruff==0.17.0`). A tool that is not in the manifest is
  reported as *unpinned* — that is the honest word for it, not a mismatch.
- A malformed or missing manifest is a named configuration error (exit `2`),
  never a silent default.

Changing a version in the manifest means **two** things: rebuild the image
(`codemend sandbox build`) and reinstall the host tool
(`pip install <tool>==<version>`). Skip one of them and the two runtimes drift
apart again.

### The writable areas, and the prefetch procedure

The container gets its writable areas as tmpfs mounts, and each one carries
its own size:

| Area | Size | Executes code | Why |
|---|---|---|---|
| `/tmp`, `/var/tmp` | 64 MB each | no (`noexec`, `nosuid`) | scratch space; the tools' caches live here |
| `/autofix-venv` | `sandbox.prefetch_venv_mb` (256 MB) | **yes** | the writable area a prefetched environment is created in; it is the one area that may execute code |

`/autofix-venv` is the one exception to `noexec`, and it is the only one: the
virtualenv's interpreter and the C extensions of the installed packages must
be loadable there. The scratch areas keep `noexec,nosuid` exactly as before.

The environment the executor builds is created on a **host bind mount** at that
path, not in the per-container tmpfs: every `docker run` is a new container,
so a venv left in the tmpfs would be gone by the judging run. The tmpfs area
is what the policy sizes and refuses; the bind mount behind it is a directory
on the operator's disk.

An area that is too small for a virtualenv is refused **before** the
container starts, with the size in force and the smallest one that works
(`codemend sandbox build`, `codemend doctor`, and every container run).
`codemend doctor` shows the sizes in force under "Sandbox / Sandbox Writable
Areas", so an operator can see whether a prefetched environment will fit
before they prefetch one.

The procedure, in order:

```bash
# 1. Build the image (pinned to scanner-versions.toml).
codemend sandbox build

# 2. Resolve the repository's dependencies into a wheelhouse, in a
#    disposable container (the host only orchestrates).
#    (The prefetch is opt-in: sandbox.prefetch_dependencies = true and
#    sandbox.prefetch_wheelhouse pointing at a directory under the operator's
#    data directory - never inside the repository.)
codemend sandbox prefetch --repo /path/to/repository

# 3. Prove the real container path: the repository's own test suite runs
#    inside the container, through the same preflight and executor the
#    repair uses.
codemend sandbox prove --repo /path/to/repository
```

**What the prefetch actually does.** The resolution runs in a **disposable
container**: the host only orchestrates it and never fetches a dependency.
The container sees the wheelhouse and nothing else - the target repository is
never mounted, because the pins travel in the command line - and it runs
non-root, with a read-only root, dropped capabilities, no-new-privileges and
the memory, CPU and process limits. Its environment is a positive allowlist
reduced to `HOME`/`LANG`/`TMP*` plus the index URL: no `PIP_*` settings, no
tokens, no cloud keys, no SSH agent.

The repository's dependency source is **parsed by CodeMend, never handed to
pip**: only strict `name==version` pins are accepted, and an option line, an
editable install, a direct URL or a path requirement is refused with the
offending line named. The wheels are resolved with `--only-binary=:all:`, so
no build backend runs anywhere. The wheels are resolved for the **image's**
platform, not the host's. The wheelhouse lives under the operator's data
directory (never inside the target repository), is emptied at the start of
every prefetch so a stale wheel cannot satisfy a requirement, and comes with
a SHA256-locked `requirements.lock` and a `prefetch-manifest.json` audit
record. The judging container installs from that lock with
`--no-index --require-hashes` and stays network-denied: the resolution
container is the only run with a network at all, and that network is
unrestricted (see the limits below) - it is a different container with a
different policy.

With no usable runtime the prefetch **refuses** with a named error. The host
path is an explicit opt-in (`sandbox.prefetch_on_host = true`), and the result,
the manifest and the command's output all say when it was taken.

Neither the wheelhouse nor the virtualenv may live inside the target
repository - both are refused there, because a repository that could rewrite
its own wheelhouse would be grading itself. Put them under the operator's data
directory.

What remains is a limit of the design, not a gap in the work:

- **The resolution container's network is unrestricted.** Docker's bridge
  network has no per-host restriction, and that was measured on this host: the
  resolution container reached pypi.org, example.com and a raw IP
  (1.1.1.1:443). What bounds it is not the network but the command - the only
  thing it ever runs is the pip invocation CodeMend builds (our own parsed
  pins, the operator's index, `--only-binary=:all:`, so nothing is ever
  built), it carries no credentials, sees no host filesystem, has a read-only
  root, runs non-root with dropped capabilities, and is disposable. The one
  posture with no egress at all is `sandbox.network = "disabled"`, where the
  prefetch refuses instead of resolving without one. An operator who needs the
  egress restricted to one host must enforce it outside the container: a
  private index they control, or a firewall on the host that runs the
  resolution. The judging run, which executes the repository's code, is
  network-denied and installs only the hash-locked wheels it was given.
- **The image must carry the scanner tools**; a tool the image does not have
  is reported as unavailable, never as a clean result, and the versions the
  image and the host run are pinned in `scanner-versions.toml`. A project's
  own dependencies are carried by a **derived image**
  (`codemend sandbox build-image --repo PATH`), built from the same wheelhouse
  with `--no-index --find-links --require-hashes` and no network.

## Storage paths

State does not live in the scanned repository by default. Paths come from
`platformdirs` with application name `AutoFixOS` and author `AutoFixOS`, and can
be overridden with `AUTOFIX_CONFIG_DIR` / `AUTOFIX_DATA_DIR`.

```bash
codemend config show --paths
```

Captured on Windows (PowerShell):

```text
                            CodeMend Storage Paths
+------------------------------------------------------------------------------+
| Resource      | Filesystem Path                                              |
|---------------+--------------------------------------------------------------|
| config_dir    | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS             |
| config_file   | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS\config.toml |
| data_dir      | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS             |
| db_path       | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS\autofix.db  |
| artifacts_dir | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS\artifacts    |
| worktrees_dir | C:\Users\<user>\AppData\Local\AutoFixOS\AutoFixOS\worktrees    |
+------------------------------------------------------------------------------+
```

On Windows the name is doubled (`AutoFixOS\AutoFixOS`) because `platformdirs`
appends the author as a subdirectory. Spec section 8.1 suggests
`%LOCALAPPDATA%\AutoFixOS\`; the implemented path is what `config show --paths`
prints, and that is authoritative.

See [`backup-restore.md`](backup-restore.md) for the same paths on Linux and
macOS (inferred from `platformdirs`, not observed on those hosts) and for backup
guidance.

## Configuration

Effective configuration is shown with secrets redacted:

```bash
codemend config show           # TOML, redacted
codemend --json config show    # JSON, redacted
codemend config validate       # validate the active config file
codemend config validate -c path/to/config.toml
codemend policy show           # active [policy] table
codemend policy validate .autofix.toml
```

`-c/--config` exists on **`config validate` only**. Other commands always use
the `config.toml` in the config directory (or the `AUTOFIX_CONFIG_DIR`
override); there are no per-setting CLI flags in this release.

### Precedence

Later sources override earlier ones (`config/loader.py::load_config`):

1. Built-in secure defaults (`config/schema.py`).
2. User config file (`config.toml` in the config dir).
3. Repository policy file: `.autofix.toml` in the scanned path, else
   `autofix-policy.toml`. **Sanitised before merge through an allowlist**: only
   `policy.allowed_repair_categories` (intersected with the operator's list),
   `policy.require_regression_test` and `policy.forbid_protected_path_edits`
   (both tighten-only) survive. Every other key - `policy.mode`, the risk tier
   and severity bar, `scanners.tool_paths`, and anything under `sandbox`,
   `llm`, `github`, `resources`, `logging` or `storage` - is dropped.
4. Environment variables:
   - `AUTOFIX_POLICY_MODE` or `AUTOFIX_MODE` -> `policy.mode`
   - `AUTOFIX_LLM_PROVIDER` -> `llm.provider`
   - `AUTOFIX_LLM_API_KEY` or `OPENAI_API_KEY` -> `llm.api_key`
   - `AUTOFIX_SANDBOX_RUNTIME` -> `sandbox.runtime`
   - `AUTOFIX_CONFIG_DIR`, `AUTOFIX_DATA_DIR` -> storage locations
5. Explicit API overrides (the CLI exposes no per-setting flags; this layer is
   for programmatic callers).

### Defaults worth knowing

| Setting | Default | Effect |
|---|---|---|
| `policy.mode` | `report` | Scans never modify source unless a repair mode is explicitly selected |
| `policy.failure_severity_threshold` | `high` | A high or critical finding forces scan exit code `3` |
| `policy.allowed_repair_categories` | `code_quality`, `lint`, `formatting`, `type_error` | Findings outside these are never auto-repaired |
| `policy.risk_tier_allowlist` | `["A"]` | Higher risk tiers are not auto-repaired |
| `scanners.enabled` | `ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets` | The validated Phase 2 matrix (`SUPPORTED_SCANNER_IDS`) |
| `scanners.optional` | `[]` | Named scanners whose failure, timeout or absence is reported but never sets exit `4` |
| `scanners.timeout_seconds` | `300` | Per-scanner timeout |
| `scanners.max_output_bytes` | `10000000` | Per-scanner raw-output cap |
| `llm.provider` | `none` | No model is contacted; the deterministic fixers are the only patch source. `mock` is the explicit test double, `openai` selects the real OpenAI-compatible client (requires consent, key, endpoint) |
| `sandbox.runtime` | `docker` | Repository tests, `py_compile` and patch tools run in a disposable container. Usable only when the CLI, daemon and `sandbox.docker_image` are present; otherwise repair refuses. `process` is trusted-local execution, not isolation |
| `sandbox.docker_image` | `autofix-sandbox:scanner-tools` | Image the container executor runs commands in; it must carry the scanner tools, and repair refuses if it is not present locally. Build it with `docker build -t autofix-sandbox:scanner-tools docker/sandbox-image` |
| `sandbox.deny_network` | `true` | Container runs get `--network none`. Not enforced in `process` mode |
| `storage.artifact_retention_days` | `30` | Artifact retention |
| `storage.audit_retention_days` | `90` | Audit retention |

### Scanner selection

- `scanners.enabled` is the list of adapters a scan runs. Unknown ids are a
  **configuration error, exit code `2`** - they are no longer silently dropped.
  The message is `Unknown scanner id(s) in scanners.enabled: <ids>. Run
  'autofix doctor' to list the registered scanner ids.` An empty list is also an
  error.
- Aliases are resolved to the registered id (`scanners/registry.py`):
  `osv` -> `osv-scanner`, `detect_secrets` -> `detect-secrets`,
  `pip_audit` -> `pip-audit`, `secrets` -> `secrets-regex`,
  `gitleaks-scan` -> `gitleaks`.
- The **validated matrix** is `ruff`, `mypy`, `bandit`, `pip-audit`,
  `detect-secrets`. The **experimental, registered but unvalidated** adapters
  are `secrets-regex`, `semgrep`, `gitleaks`, `trivy`, `checkov`, `pyright`,
  `osv-scanner`. Experimental adapters run when named and `doctor` labels their
  tier as `experimental`; see [`supported-matrix.md`](supported-matrix.md).
- A scanner named in `scanners.optional` is reported when it fails, times out or
  is absent, but never produces exit `4`.
- **A `config.toml` written by an older release keeps its old list.** The
  historical default was `["ruff", "bandit", "gitleaks", "osv", "semgrep"]`, so
  an upgraded install can still select scanners that the current default no
  longer includes - and if those binaries are not installed, `doctor` reports
  `[FAIL]` and scans can exit `4`. Re-run `codemend init --force` to regenerate
  the current default, or edit `scanners.enabled` by hand.

## Exit codes

These are the stable exit codes defined in
`src/autofix_os/domain/exit_codes.py` and required by spec section 2.4.

| Code | Meaning |
|---:|---|
| `0` | Command completed; for scans, no policy-defined blocking condition was found. This does not mean the project is bug-free. |
| `1` | Unexpected application/internal failure. |
| `2` | Invalid arguments or invalid configuration. |
| `3` | Findings violate the configured failure threshold. |
| `4` | One or more required scanners or checks failed, timed out, or were unavailable. |
| `5` | Repair was attempted but not verified or was rejected - including the case where no deterministic fixer applies to the finding, so no patch was produced at all. |
| `6` | Operation was cancelled or exceeded its deadline. |
| `7` | Authentication/authorization or external-provider operation failed. |
| `8` | A protected action needs an approval, and the approval on file does not cover the exact patch (the patch digest does not match). The mismatching patch is refused, not applied. |
| `9` | The sandbox runtime or the permission boundary could not be established. The run stops; it never silently downgrades to running repository code on the host. |

### How the codes are chosen

For `scan` / `run`, in this order:

1. **`3`** if a finding meets `policy.failure_severity_threshold`
   (`threshold_violated`). **This takes precedence over `4`: a run with both a
   blocking finding and a failed required scanner exits `3`.**
2. **`4`** otherwise, if a **required** scanner reported `not_installed`,
   `timed_out` or `failed` (or raised).
3. **`2`** if configuration is invalid - unknown scanner ids, an empty
   `scanners.enabled`, or a config file that fails validation.
4. **`0`** otherwise.

A scanner that is *not applicable* to the project (`unsupported`) or was *not
requested* for the run (`skipped`) is a gap, not a failure: on its own it never
produces exit `4`. Such a run reports `status = "incomplete"` and
`clean = false` and exits `0` - unless a finding also breaches the failure
threshold, which takes precedence and yields `3`. Exit `4` is reserved for
scanners that failed, timed out, or were missing.

The run's own `status` and `clean` fields are separate from the exit code:

- `status` is `"incomplete"` when any required scanner failed **or** any scanner
  did not run; otherwise `"completed"`.
- `clean` is `true` only when the exit code is `0`, no scanner failed or was
  skipped/unsupported, **and the run produced no findings at all**. A run with
  low-severity findings still exits `0` but is not `clean`.

Practical mappings in the current code:

- `doctor`: `4` when any check has status `error`.
- `db check`: `4` when any integrity, foreign-key, WAL, or artifact check fails;
  `0` when every check passes (a missing database is a failed check).
- `backup create` / `backup restore`: `2` for a request that cannot be carried
  out (missing database, non-empty destination, overwrite without `--force`),
  `4` when bundle verification fails, `0` on success.
- `repair`: `5` when the repair is not verified or was rejected; `5` as well
  when no deterministic fixer applies to the finding - the run then ends
  `unresolved` with the named reason `NO_DETERMINISTIC_FIXER_REASON`
  (`src/autofix_os/orchestration/repair_executor.py:78`); `0` when verified.
- `apply` / `accept`: `8` when the approval on file does not cover the exact
  patch digest that is about to be applied. The mismatching patch is refused and
  nothing is applied (`src/autofix_os/domain/exit_codes.py:30`).
- `repair` / `verify` under `sandbox.runtime = "docker"`: `9` when the sandbox
  preflight cannot establish the isolation boundary (no Docker CLI, no daemon,
  or a missing image). The run stops - it never falls back to running
  repository code on the host (`src/autofix_os/sandbox/preflight.py:64`,
  `src/autofix_os/domain/errors.py:52`).
- `github auth status` / `github repos` / `github scan`: `7` on `gh`
  authentication or provider failure.
- `config validate` / `policy validate`: `2` on invalid input.
- Any unhandled exception: `1`.

## Upgrade, schema migration and rollback

Installing a newer CodeMend over an existing state directory does not delete
user state. Three different mechanisms are involved, and they are not the same
thing.

**1. Self-healing schema - what the CLI actually does.**
Every database-backed command opens the database through `get_session()` ->
`ensure_schema()` (`src/autofix_os/persistence/database.py`). `create_all()`
creates missing *tables*, and a second pass issues
`ALTER TABLE ... ADD COLUMN` for missing *columns*. The pass is additive,
forward-only and idempotent: it never drops or rewrites a column. Additive
schema changes therefore need no migration step at all. The one thing it cannot
do is add a *foreign key* to a table that already exists - see section 2.

`codemend doctor` does **not** perform this pass - it only opens the file and
reads `journal_mode`. After `doctor` on a brand-new data directory the database
file exists but has zero tables; the schema appears the first time a real
DB-backed command (`runs`, `findings`, `scan`, ...) runs.

**2. Alembic migrations - present, unused by the CLI, and replayable.**
Six revisions live in `alembic/versions/`, chained `3e45f2335302` ->
`15cfe4cd6b35` -> `dd909301a090` -> `a7c41f0be2d9` -> `7f3a91c2b4d8` ->
`c4e1a7d90b23` (head). The CLI never invokes Alembic, and nothing records a
revision: a database the application has opened carries the 21 tables the ORM
declares and **no `alembic_version` table**.

Because the application builds its schema with `ensure_schema` and not with
Alembic (`src/autofix_os/persistence/database.py:67-85`), a real database is
*partially self-healed*: it can already carry the tables and columns a revision
is about to create. Every revision is therefore **guarded** - `create_table` and
`add_column` run only when the object is missing
(`alembic/versions/7f3a91c2b4d8_run_plans_approvals_commands.py:32-52`), and the
newest revision inspects the existing keys before it touches a table
(`alembic/versions/c4e1a7d90b23_add_missing_foreign_keys.py:52-77`). The
consequence an operator can rely on: **`alembic upgrade head` over an
`ensure_schema` database does not raise** - the chain replays into the shape
that is already there.

The newest revision `c4e1a7d90b23` adds the three foreign keys the ORM
declares but the earlier chain only ever created as plain columns
(`repair_attempts.repair_task_id`, `repair_tasks.repair_task_id`,
`repositories.organization_id`), each with the `ON DELETE` action the ORM
declares: `CASCADE` for the two `repair_task_id` columns and `SET NULL` for
`repositories.organization_id`
(`alembic/versions/c4e1a7d90b23_add_missing_foreign_keys.py:41-45`). A key that
already exists with a different action is corrected rather than left
mismatched. After this revision a **fresh alembic-built database matches the
ORM metadata exactly** - `compare_metadata` reports no differences, which is
what `tests/unit/test_migration_idempotent.py::test_migrated_schema_matches_the_orm_metadata`
asserts.

One thing the self-healing path cannot do: `ensure_schema` adds missing *tables*
and *columns* but never adds a foreign key to a table that already exists. That
is why the Alembic path still has a use - it is the only way to put the three
foreign keys onto an existing database.

`alembic/env.py` takes its URL from
`autofix_os.config.settings.database_url`, whose default is the CWD-relative
`sqlite:///./autofix.db` - **not** the platformdirs data directory. To run
Alembic deliberately, point it at a **copy** of the state database (never live
state). An empty database initialises cleanly; a database the application has
already healed needs a stamp first, because there is no revision row to start
from:

```bash
# Point at a COPY of the db_path printed by `codemend config show --paths`.
AUTOFIX_DATABASE_URL="sqlite:///<data_dir>/autofix.db" alembic stamp a7c41f0be2d9
AUTOFIX_DATABASE_URL="sqlite:///<data_dir>/autofix.db" alembic upgrade head
```

That is the sequence the test suite drives against a real `ensure_schema`
database (`tests/unit/test_migration_idempotent.py::test_upgrading_a_self_healed_database_does_not_raise`).
Do **not** point it at live state. Treat the self-healing path above as the
supported one, and back up first if you intend to try it.

**3. Rollback.** No `alembic downgrade` has been tested. There is an
`codemend db` command group, but it only contains `db check` (health reporting);
it has no migration or downgrade command. The only supported rollback is
restoring the pre-upgrade backup - see [`backup-restore.md`](backup-restore.md).

Rules:

- **Back up before upgrading.** The database is the only durable state.
- Do not restore a database written by a newer schema into an older binary. The
  self-heal pass only adds; it never reverses changes.
- Upgrading is "stop, install, start, verify": no in-place migration step is
  required for additive changes, because the first command performs it.

## Common workflows

```bash
# 1. Check the environment.
codemend doctor

# 2. Initialise local state.
codemend init

# 3. Report-only scan of the current directory (never modifies files).
codemend scan .
codemend --json scan . --mode report     # --json is a global option

# 4. Inspect the run.
codemend runs --limit 10
codemend status <RUN_ID>
codemend findings <RUN_ID> --severity high
codemend findings <RUN_ID> --evidence    # stored evidence + checksum verification
codemend logs <RUN_ID>

# 5. Repair a single eligible finding (isolated worktree; active tree untouched).
codemend repair <RUN_ID> --finding <FINDING_ID>
codemend diff <RUN_ID> --finding <FINDING_ID>

# 6. Export a verified patch, then accept it on a new branch. `apply`
#    records an approval for the exact patch digest and refuses when a
#    different patch would ride on it.
codemend export patch <RUN_ID> --output fix.patch
codemend apply <RUN_ID> --branch autofix/my-fix --approver <you>

# 7. Generate a report.
codemend report <RUN_ID> --format sarif --output report.sarif
codemend report <RUN_ID> --format json    # includes evidence_artifacts[].verified

# 8. Clean AutoFix-owned temporaries (dry-run by default).
codemend clean
codemend clean --no-dry-run

# 9. Back up state, verify it, and restore it when needed.
codemend backup create <BACKUP_DIR>          # new or empty directory
codemend db check                            # exit 4 if a check fails
codemend backup restore <BACKUP_DIR> --force
```

`codemend scan .` on a non-Git directory still works in `report` mode; repair
modes require a Git repository.

Also available: `run`, `resume`, `cancel`, `verify` and the `github` group. Read
[`cli-reference.md`](cli-reference.md) - several of these are **not** fully
implemented, and the reference says which.

## Recovering from a failed or interrupted run

Recovery is terminal-only, because all durable state is in SQLite:

```bash
codemend runs --limit 20            # find the run and its status
codemend status <RUN_ID>            # status, mode, base SHA, finding count
codemend logs <RUN_ID>              # durable audit events for the run
codemend logs <RUN_ID> --follow     # poll for new events until Ctrl-C
codemend findings <RUN_ID> --evidence
codemend resume <RUN_ID>            # or:
codemend cancel <RUN_ID>
codemend clean                      # then: autofix clean --no-dry-run
```

Honest limits of that path:

- `codemend resume` **only flips the run's status back to `running` and writes a
  `run_resumed` audit event.** It does not re-execute the scan or the repair and
  there is no checkpoint-replay engine. `cli-reference.md` records the same gap.
- `codemend cancel` settles the run and its repair tasks/attempts and records
  `run_cancelled`. It cannot interrupt a scanner subprocess running in another
  process.
- There is **no startup sweep** that detects interrupted runs. SQLite holds the
  last durable state, but a run left `running` by a kill stays `running` until
  you `resume` or `cancel` it explicitly. Lease/heartbeat helpers exist
  (`orchestration/leases.py`), but nothing reclaims expired leases
  automatically.
- If a crash left a worktree behind, `codemend clean` removes AutoFix-owned
  leftovers (dry-run first).
- A rejected candidate with attempt budget left is not discarded: `codemend
  repair` records `rejected -> replan -> plan` and adds a second `plans` row
  (version 2) whose `replan_reason` names the failed attempt. Version 1, the
  rejected attempt and its verification checks stay in the database, so the
  failure survives the replan. The replan is recorded, not auto-executed: patch
  generation here is deterministic `ruff`, so repeating it would only reproduce
  the identical diff.

## Backup, restore, and database health

```bash
codemend backup create <BACKUP_DIR>        # new or empty directory
codemend backup restore <BACKUP_DIR>       # refuses existing data without --force
codemend backup restore <BACKUP_DIR> --force
codemend db check                          # exit 4 if any check fails
codemend --json db check                   # JSON on stdout
codemend db check --json                   # command-local JSON flag
```

`backup create` runs `VACUUM INTO` against the live database (WAL-safe), copies
every artifact, and writes `manifest.json` with the SHA-256, size, schema
version, and tool version. `backup restore` verifies every checksum and size,
runs `PRAGMA integrity_check` and `PRAGMA foreign_key_check`, stages the result
beside the live database, rewrites absolute artifact paths, and only then swaps
the files in; a rejected bundle leaves live state untouched. `db check` reports
SQLite integrity, foreign keys, WAL mode, and artifact checksums.

Overwrite rule: `--force` is required when the live database has at least one
row in a user table or the artifact directory contains a file. A database with
zero rows (for example immediately after `codemend init`) can be replaced without
`--force`.

Bundle layout, manifest fields, and exit codes are in
[`backup-restore.md`](backup-restore.md). Restore accepts a bundle whose tool
version differs only when the format is version 1 and the manifest
`schema_version` matches the snapshot's `PRAGMA user_version`; a different tool
version restores with a warning, an unknown format or a schema disagreement is
rejected. A short concurrent-writer smoke test is in the suite; there is no
soak/high-contention benchmark.

### Scanner process-tree termination

Scanner subprocesses are now started in their own process group/session. On
timeout the broker terminates the whole descendant tree before draining output:
`taskkill /PID <pid> /T /F` on Windows; SIGTERM to the process group, then
SIGKILL after a grace period, on POSIX. Normal completion still returns captured
stdout/stderr and the real exit code; timeout still returns `timed_out=True` and
`exit_code=-1`. Covered by `tests/unit/test_process_tree.py`: on Windows the
POSIX branch is executed through WSL Ubuntu's `python3` (the escalation test
ignores SIGTERM to force the SIGKILL path), on a POSIX host it runs natively,
and it skips with that reason only when neither is available.

### `logs --follow`

`--follow` is real polling of the durable `audit_events` table, not an accepted
and ignored flag. It prints existing events, then new ones as they are appended,
one JSON object per line under `--json`, and stops cleanly on Ctrl-C. Covered by
`tests/unit/test_logs_follow.py`.

## Troubleshooting

**`python -m autofix_os.cli.main` prints a `RuntimeWarning` about
`autofix_os.cli.main` already being in `sys.modules`.**
This is a runpy warning caused by the package `__init__` importing the module.
It is harmless; the command still runs. Use the installed `autofix` entry point
to avoid it.

**`doctor` reports Docker "daemon is not responding".**
Expected if Docker Desktop is not running. Scans do not need Docker. Repairs,
`run --mode propose|autofix` and `verify` do: with `sandbox.runtime = "docker"`
they refuse to start until the CLI, daemon and configured image are all usable.
Start Docker and pull the image, or set `sandbox.runtime = "process"` and accept
trusted-local test execution.

**`repair` exits with "Repair refused: ... runtime 'docker' is not usable".**
This is the fail-closed preflight, not a bug. The message names the missing
precondition: the Docker CLI, the daemon or the configured image. Fix that, or
set `sandbox.runtime = "process"` in `config.toml` (or
`AUTOFIX_SANDBOX_RUNTIME=process`). That mode runs tests and tools as your user
on the host; it is **not** isolation.

**`doctor` reports a scanner as `[FAIL]` / the command exits `4`.**
The scanner is *required*: it is in the validated matrix, or it is named in
`scanners.enabled` and not in `scanners.optional`. **Install it.** Removing a
non-matrix scanner from `scanners.enabled`, or listing it under
`scanners.optional`, stops the *scan* from exiting `4` - but a validated-matrix
scanner stays `required_by_default` in `doctor`, so `doctor` keeps printing
`[FAIL]` and exiting `4` until the binary is actually installed. Missing
**experimental** scanners are `[WARN]` and do not affect the exit code.

**`doctor` says `Unknown scanner id(s)` / a scan exits `2`.**
`scanners.enabled` names something that is not a registered scanner id. Run
`codemend doctor` for the registered ids, and remember aliases such as `osv`.

**A scan returns exit code `3` but I expected `0`.**
Exit `3` means a finding met `policy.failure_severity_threshold` (default
`high`). Review with `codemend findings <RUN_ID>`, or raise the threshold in
`config.toml`.

**A scan returns exit code `4`.**
At least one **required** scanner failed, timed out, or was unavailable. Read
the `errors`/warnings the command prints and the `error_summary` on the run. A
missing scanner is not a clean scan. A scanner that is `unsupported` (not
applicable to the project) or `skipped` does **not** produce exit `4`; it marks
the run `incomplete` and not clean while still exiting `0`. Note that exit `3`
wins over exit `4` when a finding also breaches the threshold.

**A scan returns `0` but finds nothing.**
Exit `0` means no *blocking* condition was found for the scanners that ran. It
is not a security guarantee, and it is affected by which scanners your
`config.toml` selects (see [Scanner selection](#scanner-selection)).

**`codemend config show` prints settings without `[section]` headers.**
Rich interprets `[section]` as markup, so the human-readable TOML loses table
headers (and may wrap long values). Use `autofix --json config show` for the
complete structure. This is a display quirk only; the config file itself is
unchanged.

**`autofix --json <command>` fails with `No such option: --json`.**
`--json` is a **root-level** option and must come before the command:
`autofix --json scan .`, not `codemend scan . --json`.

**`codemend verify <RUN_ID>` prints `REJECTED` / exits `5`.**
That is the gate working. `verify` rebuilds each candidate patch in a fresh
worktree at the recorded base and re-runs integrity, apply, diff policy,
workspace, syntax, test, origin-rescan, secret-rescan and new-findings checks.
The `unit_tests` check runs the suite once on the pristine base commit and once
on the candidate, compares test ids, and fails only on *newly* failing tests;
failures already present at the base are printed as pre-existing and do not
block. A baseline that cannot run (executor error, timeout, unreadable report)
is `inconclusive`, never `verified`. Exit `0` means every required check passed.
A `unit_tests: not_applicable`
result is a recorded gap, not a pass. See
[`cli-reference.md`](cli-reference.md#verify).

**`github publish` says success but no PR appears.**
Check the run state first. Publication refuses unless the attempt is `verified`,
a checked patch artifact exists, and the target branch is not the default
branch. It then pushes a dedicated `autofix/...` branch without force and opens
a draft PR, printing the PR URL. A missing `gh` authentication or an
unreachable remote fails loudly with exit `7`; nothing is pushed. See
[`github.md`](github.md).

**`codemend logs <RUN_ID> --follow` keeps running / a new event has not appeared
yet.**
`--follow` polls the durable `audit_events` table every 0.5 seconds and prints
only events it has not printed yet, so a newly appended event can take up to one
poll interval to appear. Ctrl-C stops the stream cleanly (exit `0`, no
traceback). Use `autofix --json logs <RUN_ID> --follow` for one JSON object per
line. Without `--follow` the command is unchanged: it prints stored events once
and exits.

**Artifact evidence shows `verified=no` after a restore, yet commands succeed.**
The `artifacts.path` column stores an **absolute** path. If you restored the
database and `artifacts/` into a different directory, every row still points at
the old location, and evidence verification degrades silently while commands
still exit `0`. Restore to the identical absolute data directory. See
[`backup-restore.md`](backup-restore.md).

**The worktree directory grows.**
Repair worktrees are removed after each attempt. Run `codemend clean` (dry-run
by default) to remove AutoFix-owned leftovers and expired artifacts.

## Phase 7 scope: what this release does and does not include

Phase 7 (production hardening and release) was executed as a **partial,
documentation-only slice**. The two documents in scope are this file and
[`backup-restore.md`](backup-restore.md). Stating the omissions is part of the
release contract; spec section 19 item 5 forbids describing untested capability
as working.

Delivered and verified in this slice:

- `docs/operations.md` and `docs/backup-restore.md` corrected against the code
  and the real CLI, with the audit recorded in
  [`testing/phase7_docs_verification.md`](testing/phase7_docs_verification.md).
- Upgrade, state-migration and rollback behaviour documented (spec 14.3).
- The terminal-only recovery path for a failed or interrupted run documented
  (spec 13.3), including what `resume` and `cancel` actually do.
- Artifact-checksum validation documented through
  `codemend findings <RUN_ID> --evidence` and
  `codemend report <RUN_ID> --format json`.

**Not done in this slice - explicitly out of scope, and not claimed anywhere:**

| Item | Status |
|---|---|
| SBOM generation for release artifacts (spec 14.3) | **Not implemented.** No SBOM is produced, and no command generates one. |
| Release packaging (standalone executable, signed/checksummed artifacts, pinned scanner images) | **Not implemented.** Install from source as a Python package; spec 14.1 forbids claiming standalone packaging until it is tested per OS. |
| Load / long-run tests (Phase 7) | **Not run.** No throughput, endurance or soak results exist. |
| Sandbox isolation tests (Phase 7, 13.3) | **Run against a live daemon.** The image was built and a real repository test suite ran inside it (`tests/integration/test_sandbox_container_real.py`, `tests/integration/test_sandbox_prove_real.py`), through the same preflight and executor the repair uses (`codemend sandbox prove`). What remains unproven is that no *adversarial* escape has been attempted against the container boundary: the isolation is exercised, not attacked. |
| Known-issue benchmark corpus and metrics (spec 13.2) | **Not present.** No precision/recall, fix-rate or regression numbers are published. |
| `codemend db check` (spec 8.3) | **Implemented after the Phase 7 docs slice.** See [Backup, restore, and database health](#backup-restore-and-database-health). `doctor` still reports storage presence and WAL mode only. |
| Backup/restore commands (spec 8.3) | **Implemented after the Phase 7 docs slice.** `codemend backup create` / `restore`; covered by `tests/unit/test_backup_restore.py`. |
| Run-bundle export with manifest and checksums (spec 8.4) | **No CLI command.** `ArtifactRegistry.export_bundle` exists in code with zero call sites. The backup bundle has its own manifest but is not a run-bundle export. |
| Retention by artifact category (spec 8.4) | **Not implemented.** Only the two global settings above exist. |

See the known-gaps list in [`CHANGELOG.md`](../CHANGELOG.md) and
[`supported-matrix.md`](supported-matrix.md) for release-wide limitations that
predate this phase.


## Scheduled live GitHub and LLM-provider checks

The opt-in workflow `.github/workflows/live-lanes.yml` has two independent
self-hosted Windows jobs. The GitHub-contract job needs GitHub CLI plus the
repository-scoped token permissions to create and clean up a temporary draft
PR. The LLM-provider job is read-only and does not depend on the GitHub job.

### Provider configuration

The provider lane reads these repository settings:

- `AUTOFIX_LLM_ENDPOINT` variable; default: `http://localhost:20128/v1`.
- `AUTOFIX_LLM_MODEL` variable; default: `openrouter/qwen/qwen3.8-27b:free`.
- `AUTOFIX_LLM_API_KEY` secret.

The local router must be running **on the self-hosted runner's Windows host**
and must serve an OpenAI-compatible `GET /models` endpoint. The configured
model ID must exactly match an ID returned by that endpoint. A router running
in an interactive user's session may not be available to the Actions service;
verify the listener from the same Windows account/session used by the runner.

Safe preflight checks (do not print the key or dump environment variables):

```powershell
$uri = [Uri]$env:AUTOFIX_LLM_ENDPOINT
Get-NetTCPConnection -State Listen -LocalPort $uri.Port -ErrorAction SilentlyContinue
if ([string]::IsNullOrWhiteSpace($env:AUTOFIX_LLM_API_KEY)) {
  throw 'AUTOFIX_LLM_API_KEY is not configured in the runner environment'
}
$headers = @{ Authorization = 'Bearer ' + $env:AUTOFIX_LLM_API_KEY }
$models = Invoke-RestMethod -Uri ($env:AUTOFIX_LLM_ENDPOINT.TrimEnd('/') + '/models') -Headers $headers -TimeoutSec 15
$ids = @($models.data | ForEach-Object { [string]$_.id })
if ($ids -notcontains $env:AUTOFIX_LLM_MODEL) {
  throw 'Configured model is not advertised by the endpoint'
}
'LLM endpoint and configured model are available.'
```

Do not write the value of `AUTOFIX_LLM_API_KEY` to a log, command transcript,
workflow output, issue, or pull-request comment.

### Guarded direct-provider fallback

If the local endpoint is unavailable, the workflow may use the direct
OpenRouter fallback only when all of these checks pass:

1. The configured endpoint is loopback (for example, `localhost`); the
   fallback must never forward the configured credential to an arbitrary
   custom endpoint.
2. The secret has the expected OpenRouter key prefix.
3. The configured model is explicitly namespaced `openrouter/`.
4. The direct OpenRouter models endpoint advertises the configured model.

If any check fails, the provider lane must remain failed. Do not weaken these
guards to turn a missing or mismatched credential into a passing test.

### Diagnose CI failures correctly

The hosted PR CI/Security matrix and the self-hosted live provider lane are
separate systems. A failed hosted job with no steps and no job log is **not**
a test result. Check the run's job step list and annotations; if no runner
started, resolve the GitHub Actions billing/spending-limit or runner-entitlement
problem with the repository/account owner or GitHub Support before interpreting
the result as a source failure.

The live provider lane is accepted only when the real provider tests execute,
the collected test count meets the workflow's minimum, and no test is skipped.
A passing GitHub-contract lane does not imply that LLM completion, usage
metadata, or cost accounting passed.
