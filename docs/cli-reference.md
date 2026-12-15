# CLI reference

Reference for every command that **actually exists** in
`src/autofix_os/cli/main.py`, `src/autofix_os/cli/commands.py` and
`src/autofix_os/cli/spec_commands.py`. Commands in the proposal that are not
listed here do not exist.

Executable name: `codemend` (canonical), with legacy aliases `repofix` and `autofix`.
All three console scripts run the same Typer application, as does
`python -m autofix_os.cli.main`.

Implementation status is stated per command. Spec section 19 item 5 forbids
presenting an unimplemented behaviour as working.

## Global options

These apply before the command name, for example
`codemend --json findings <RUN_ID>`.

| Option | Effect |
|---|---|
| `--no-color` | Disable ANSI colour/styles. `NO_COLOR` is also honoured (`cli/render.py`) |
| `-q`, `--quiet` | Suppress non-essential progress; sets log level to `WARNING` |
| `-v`, `--verbose` | Verbose diagnostics; sets log level to `INFO` |
| `--debug` | Debug logging (`DEBUG`) |
| `--json` | Emit machine-readable JSON to **stdout** and JSON logs |
| `-c`, `--config` | Use this configuration file instead of the default one |
| `--provider` | Model provider for this run (`none` -- the default, no model --, `mock`, `openai`, `ollama`, `custom`, `opencode`) (`config/schema.py:123`) |
| `--model` | Provider-specific model identifier |
| `--no-model` | No model at all: the provider is set to `none` (`NullLLMProvider`), which produces no output, so no repository content leaves the machine and no fabricated output can become a patch (`cli/spec_commands.py:182`, `llm/llm.py:478`). Repairs are limited to deterministic fixers; a finding with no applicable deterministic fixer ends `unresolved` with the named reason `NO_DETERMINISTIC_FIXER_REASON` and exit code 5 (`orchestration/repair_executor.py:78`). No plan row is written -- nothing was planned -- and the attempt records diagnosis `not_run` and plan `{"model_assistance": "disabled"}` (`application/repair_service.py:246`, `application/repair_service.py:277`) |
| `--offline` | Prohibit network access. Scanners that require it are reported as unavailable, never as clean |
| `--yes` | Confirm a protected action the policy has already permitted. It never bypasses a protected-operation rule |

Running `repofix` with no command prints help (`no_args_is_help=True`) and
`add_completion=False`, so no shell-completion command exists.

## Exit codes

All commands use the stable codes from `domain/exit_codes.py`. The numbers
are the published contract of this build and are never renumbered.

| Code | Meaning in this build | Proposal section 5.3 category |
|---:|---|---|
| `0` | completed successfully; no blocking condition | completed successfully |
| `1` | internal error | (the proposal uses `1` for "findings remain") |
| `2` | invalid arguments or invalid configuration | invalid arguments or configuration |
| `3` | findings reached the threshold, or a policy refusal | (the proposal uses `3` for "tool unavailable") |
| `4` | scanner or check failure | (the proposal uses `4` for "sandbox unavailable") |
| `5` | repair unverified or rejected | (the proposal uses `7` for "verification failed") |
| `6` | cancelled or deadline exceeded | (the proposal uses `6` for "approval required") |
| `7` | authentication or provider failure | tool, runtime or provider unavailable |
| `8` | approval required; no protected action was taken | approval required |
| `9` | sandbox or permission boundary could not be established | sandbox or permission boundary unavailable |

The machine-readable mapping lives in
`autofix_os.domain.exit_codes.SPEC_SEMANTIC_BY_CODE`.

---

## Top-level commands

### `version`

```text
codemend version
```

Prints the version and, with `--json`, build metadata. **Implemented and
verified.**

### `init`

```text
codemend init [--force|-f]
```

Creates the config directory, data directory, artifacts and worktrees
directories, writes a default `config.toml` (not overwritten unless `--force`),
and creates the SQLite schema. JSON keys: `status`, `config_file`, `data_dir`,
`db_path`. **Implemented.**

### `doctor`

```text
codemend doctor
```

Runs prerequisite checks: Python, Git, repair execution/sandbox guarantee,
every registered scanner (with version where available), GitHub CLI auth,
storage/WAL, and LLM provider configuration.

- Exit `0` when no check has status `error`.
- Exit `4` when any check has status `error`.
- Missing optional tools are `warning`; missing default-matrix scanners are
  `error`.

The Sandbox / Repair Execution check reports the **real** guarantee: with the
default `sandbox.runtime = "docker"` it is PASS (with the image name) only when
the CLI resolves, the daemon answers and the configured image is present;
otherwise it is an error naming the missing precondition. With `runtime =
"process"` it is a warning that repository tests, `py_compile` and patch tools
will run on the host and this is not isolation. JSON keys: `status`
(`ok`/`failed`), `checks[]` with `category`, `name`, `status`, `message`,
`details`, `remediation`. **Implemented.**

---

## Scanning

### `scan`

```text
codemend scan [PATH] [--mode|-m report|propose|autofix] [--ref REF]
```

Scans without modifying files in `report` mode. Captures the base commit SHA and
dirty-worktree state, records the repository and an `AnalysisRun`, runs the
enabled scanner adapters through the validated matrix, normalizes/deduplicates
findings with provenance, and prints a summary plus the run ID.

JSON keys include `run_id`, `status`, `base_commit_sha`, `is_dirty`, `summary`
(structured), `scanners`, `gaps`, `findings` (with evidence), `errors`,
`exit_code`.

Exit codes: `3` when findings meet `policy.failure_severity_threshold`; `4` when
a required scanner failed, timed out or was unavailable; otherwise `0`,
including when a scanner was `unsupported` (a gap, so the run is `incomplete`
and `clean = false`). A non-Git directory is allowed in `report` mode (base SHA
becomes 40 zeros). The target is validated before any scanner runs: a protected
system/OS/application location (see [`security.md`](security.md#3-path-safety))
is refused with `RepositoryError` - `Refusing to scan <path>: ...` - and exit
`1`, rather than scanning it. **Implemented.**
Scan execution uses host subprocesses for the scanner tools; scanners inspect
files rather than executing repository code.

### `run`

```text
codemend run [PATH] [--mode|-m report|propose|autofix] [--policy POLICY]
```

Runs the scan and, in `propose`/`autofix` mode, attempts only findings that
satisfy `eligible_for_autorepair` (category allowlist, high confidence, not
high-risk), capped at `resources.total_findings_cap`. Each attempted repair
goes through the independent verification gate. In `autofix` mode it refuses to
start if `policy.allowed_repair_categories` is empty.

`--policy PATH` loads an explicit operator TOML override. It is filtered
through the same allowlist as a repository policy, so only
`policy.allowed_repair_categories`, `policy.require_regression_test` and
`policy.forbid_protected_path_edits` survive; everything else in the file is
ignored. Because the file is operator-supplied, its category list replaces the
configured one rather than being intersected with it, and the two audit gates
can only be turned on. It does **not** grant `policy.mode`,
`scanners.tool_paths` or any sandbox/LLM/GitHub/storage setting. JSON keys add
`mode`, `repairs_attempted`,
`repairs_verified`, `repairs_skipped`, `repair_errors`. Exit precedence:
scanner failure `4`, findings threshold `3`, otherwise `5` if repairs were
attempted and none verified. **Implemented and bounded.**

---

## Inspecting runs

### `status`

```text
codemend status RUN_ID
```

Prints status, mode, base commit and finding count. Unknown run ID -> exit `2`.
**Implemented.**

### `runs`

```text
codemend runs [--limit|-n N]     # default 20
```

Lists recent runs newest-first. JSON is a list of run objects. **Implemented.**

### `findings`

```text
codemend findings RUN_ID [--severity|-s LEVEL] [--status STATUS]
                       [--category CATEGORY] [--scanner ID]
                       [--sort severity|file|rule] [--limit N] [--evidence]
```

Lists normalized findings, optionally with lifecycle status/category/scanner
filters. `--evidence` prints the stored artifact id, checksum, verification and
redacted excerpt for every source observation. **Implemented.**

### `logs`

```text
codemend logs RUN_ID [--follow]
```

One-shot mode prints stored audit events. `--follow` polls the durable SQLite
audit table and streams new events (one JSON object per line with `--json`);
Ctrl-C / closed pipe stops cleanly. **Implemented; streaming tested.**

---

## Repair and verification

### `repair`

```text
codemend repair RUN_ID --finding|-f FINDING_ID
```

Targets one finding. Checks policy eligibility, refuses unsafe sandbox
configuration (exit `9`, `domain/errors.py:48`), creates an isolated Git
worktree at the base SHA, runs diagnosis/planning through the configured
provider (`none` by default: no model is contacted, and the deterministic
fixers are then the only patch source, `config/schema.py:123`),
generates a candidate patch scoped to the finding's file, enforces the diff
policy (deleting protected tests, CI workflows, security policy or lint/type
configuration is always refused; modifying them is refused with
`policy.forbid_protected_path_edits`, the default), and calls the shared
`VerificationEngine`. The attempt becomes `verified` only if required checks
pass. The worktree is removed in `finally`.

JSON keys: `task_id`, `attempt_id`, `finding_id`, `status`, `summary`, `checks`,
`exit_code`. Exit `5` when the outcome is not `verified`. **Implemented; the
verified path is covered by `tests/integration/test_repair_service_verified.py`.**

### `verify`

```text
codemend verify RUN_ID [--finding|-f FINDING_ID]
```

The real independent gate. It loads the persisted patch and checksum, requires
an exact/current base commit, creates a fresh AutoFix-owned worktree, applies
the patch, and runs: patch integrity, base freshness, patch apply, diff policy,
workspace/unexpected-file check, syntax compile, repo tests against both the
pristine base commit and the candidate (compared per test id; pre-existing
failures are reported, not fatal, and an unreadable baseline is
`inconclusive`), originating scanner rescan, secret rescan, and newly
introduced high/critical findings.
Every check is persisted as a `VerificationCheck` row plus a checksummed
verification-report artifact.

A required `skipped`/`inconclusive` check can never yield `verified`. The
origin-scanner rescan also requires the rule to be less frequent than the
recorded baseline, and unknown ids in `scanners.enabled` make the new-findings
check `inconclusive` rather than `not_applicable`. JSON:
`run_id`, `status` (`verified`/`rejected`/`inconclusive`/`stale`), `exit_code`,
`summary`, `attempts[]` with per-check status/output. Exit `5` unless every
attempt verifies. **Implemented and covered by engine + CLI tests.**

### `resume`

```text
codemend resume RUN_ID
```

Delegates to `LifecycleService.resume_run`, records the checkpoint, and reports
the resulting message. It is lifecycle plumbing, not a full multi-finding replay
engine. **Implemented as plumbing.**

### `cancel`

```text
codemend cancel RUN_ID
```

Cancels a run and marks active repair attempts cancelled, releasing AutoFix
worktrees. **Implemented.**

### `diff`

```text
codemend diff RUN_ID [--finding|-f FINDING_ID]
```

Prints the candidate patch with safe terminal rendering; content is never
executed. JSON key: `diff`. **Implemented.**

### `apply`

```text
codemend apply RUN_ID --branch|-b BRANCH
```

Applies the run's patch to a **new** Git branch via a temporary worktree and
commit. Refuses an invalid branch name (exit `2`), a non-Git repository
(exit `2`), a missing patch (exit `2`), or an existing branch name. It also
refuses unless persisted evidence says verified: the patch artifact and attempt
are `verified` and the finding is `repaired` - a caller flag is not evidence.
The user's active working tree is not touched. JSON keys: `status`, `branch`,
`commit_sha`. **Implemented.**

### `export patch`

```text
codemend export patch RUN_ID --output|-o FILE
```

Writes the run's stored unified diff to a file. There is no `export report`;
use `report`. **Implemented**, but it does not re-run verification: the exported
file may be unverified. `apply` is the command that requires persisted
verification evidence; run `codemend verify` when you need fresh proof.

---

## Reporting and maintenance

### `report`

```text
codemend report RUN_ID [--format|-f text|json|sarif] [--output|-o FILE]
```

Generates a text, JSON or SARIF v2.1.0 report and prints it or writes it to
`--output`. **Implemented via `ExportService`.**

### `clean`

```text
codemend clean [--dry-run|--no-dry-run]
```

Removes AutoFix-owned temporary worktrees and expired artifacts. **Dry-run is
the default.** JSON keys: `dry_run`, `worktrees_removed`, `artifacts_removed`,
`bytes_freed`. **Implemented; retention enforcement remains conservative.**

---

## Backup and database

### `backup create`

```text
codemend backup create DESTINATION
```

Creates a WAL-consistent SQLite snapshot with `VACUUM INTO`, copies artifacts,
and writes a manifest with schema/tool version and SHA-256/size for every file.
The destination must be new or empty. **Implemented and tested**, including
corrupt-checksum and failed-restore preservation cases.

### `backup restore`

```text
codemend backup restore SOURCE [--force]
```

Verifies the manifest and every checksum, validates SQLite integrity/foreign
keys and bundle format/schema consistency, stages the result beside the live
database, rewrites artifact paths, then swaps files with rollback. Refuses an
existing non-empty database/artifact directory without `--force`; a bad backup
leaves current state intact. A bundle from a different tool version restores
with a warning. **Implemented and tested**, including a fault-injected failed
swap. JSON adds `bundle_tool_version`, `current_tool_version`, `warnings`.

### `db check`

```text
codemend db check [--json]
```

Runs SQLite `integrity_check`, `foreign_key_check`, WAL-mode verification, and
artifact checksum verification. JSON is the stable machine document. Exit `0`
when every check passes, `4` when any check fails (including a missing
database), `1` on an unexpected failure. **Implemented and tested.**

---

## Sandbox

The `sandbox` group builds the image the repair path runs in and proves that
the container path really works on this host.

### `sandbox build`

```text
codemend sandbox build [--image NAME]
```

Builds `docker/sandbox-image/Dockerfile` with `docker build`, tagged as the
configured `sandbox.docker_image` (`autofix-sandbox:scanner-tools` by default;
`--image` overrides it). A missing docker CLI or an unreachable daemon is a
**named failure with exit `9`**, and a build that fails is a named failure
too. There is no host-side fallback build.

### `sandbox prove`

```text
codemend sandbox prove [--repo PATH] [--image NAME]
```

Runs a repository's own test suite **inside** the container, through the same
preflight and the same executor the repair uses, and reports the image, the
runtime, the command, the suite's exit code and the verdict.

| Outcome | Exit | Meaning |
|---|---|---|
| The suite ran inside the container and passed | `0` | The container path is proven on this host |
| The suite ran inside the container and failed | `5` | A failing suite, not a tooling error |
| The suite could not be collected in the image | `4` | The image does not carry the repository's test dependencies |
| The runtime cannot be honoured (no CLI, no daemon, no image) | `9` | The isolation boundary could not be established |
| `--repo` names a protected system location | `2` | The target was refused before anything ran |

`--repo` defaults to the current directory and is validated with the same
path-safety guard a scan uses, so a protected system directory is refused.
`--json` emits the proof as a machine-readable document.

The image can only judge a repository whose **test dependencies are already
in it**: the default image denies the network and its root filesystem is
read-only, so a project that needs its own dependencies cannot be judged by
it - the suite fails to collect, and the proof says so instead of calling it a
failing suite.

### `sandbox prefetch`

```text
codemend sandbox prefetch [--repo PATH] [--wheelhouse DIR]
```

Resolves a repository's test dependencies **on the host**, where the network is
allowed, into a wheelhouse the judging container installs from with
`--no-index`. The container itself stays network-denied: the prefetch never
opens the network from inside it. Nothing is downloaded unless this command
asks for it, and `--repo` defaults to the current directory.


---

## GitHub

The `github` group uses the authenticated `gh` CLI. It is not required for local
analysis.

### `github auth status`

```text
codemend github auth status
```

Checks `gh auth status`, printing account, protocol and scopes. The token is
never printed. Exit `7` when not authenticated or `gh` is missing. **Implemented.**

### `github repos`

```text
codemend github repos
```

Lists accessible repositories via `gh repo list --json nameWithOwner`. **Implemented.**

### `github scan`

```text
codemend github scan OWNER/REPO [--ref REF] [--mode|-m report|propose|autofix]
```

Clones or fetches the repository into the data directory's `github_cache` and
runs the same core scan pipeline. JSON mirrors `scan` plus the repository.
**Implemented.**

### `github publish`

```text
codemend github publish RUN_ID [--draft-pr]
```

Performs a **real** publication after gates pass:

1. repair attempt is exactly `verified`, with a verified patch artifact;
2. base SHA is exact and matches the attempt/patch base;
3. changed files are within the configured limit;
4. destination is a dedicated `autofix/...` branch, never the default branch;
5. `github.enabled` is true and the repository is in `allowed_repositories`
   when that list is non-empty;
6. the patch is materialized in an isolated AutoFix clone and that branch is
   pushed without force;
7. `gh pr create` opens exactly one PR (draft by default).

The PR body carries run/attempt ids, linked findings, base SHA, changed files,
verification matrix, checks not run, residual risk, and the explicit statement
that passing checks does not prove the repository is bug-free. Auto-merge and
deploy do not exist as code paths. Durable idempotency plus `gh pr list` prevent
duplicates. JSON keys include `status` (`published`/`existing`), `branch`,
`base_branch`, `base_sha`, `commit_sha`, `changed_files`, `checks`,
`checks_not_run`, `pushed`, `existing`, `pr_url`, `pr_number`.

**Implemented and tested against a local bare remote plus fake `gh`; a live
github.com run was not exercised.** See [`github.md`](github.md).

---

## Configuration, policy, and LLM

### `config show`

```text
codemend config show [--paths]
```

Without `--paths`: effective configuration with secrets redacted. With
`--paths`: config/data/db/artifacts/worktrees locations. **Implemented.**

### `config validate`

```text
codemend config validate [--config|-c PATH]
```

Validates syntax/schema; exit `2` on failure. **Implemented.**

### `policy show`

```text
codemend policy show
```

Prints the active `[policy]` table. **Implemented.**

### `policy validate`

```text
codemend policy validate PATH
```

Validates a repository policy file (`.autofix.toml`); exit `2` if missing or
unparseable. **Implemented.**

### LLM providers

`none` is the default and contacts no model at all (`config/schema.py:123`).
`mock` -- the deterministic test double -- is an explicit opt-in and needs no
network; a configured real provider is never silently replaced by it
(`llm/openai_compat.py:660`). `openai`, `custom` and `ollama` use the real
OpenAI-compatible adapter and require `llm.data_sharing_consent = true`;
without consent the factory raises `PolicyViolationError` (exit `3`) before any
network call. `anthropic` is explicitly unsupported. See [`llm.md`](llm.md).

---

## Commands from the spec that do NOT exist

- `codemend export report` - use `codemend report`.
- `codemend db check` exists; there is no separate `codemend db migrate`.
- No TUI, web dashboard, hosted API, auto-merge, deploy, or `codemend restore`
  top-level command (use `codemend backup restore`).

## Behaviour gaps in implemented commands

| Command | Gap |
|---|---|
| `repair` / `verify` | Require a usable sandbox: `docker` only with CLI + daemon + configured image, else the fail-closed preflight refuses; `process` is trusted-local, not isolation. The container path was proven on the machine this was built on - the image was built and a real repository suite ran inside it (`tests/integration/test_sandbox_container_real.py`, `tests/integration/test_sandbox_prove_real.py`); no adversarial escape attempt has been made against the container boundary |
| `github publish` | The push is proven over a real transport against a local bare remote (`tests/integration/test_github_publish_local_push.py`); only the `gh` CLI boundary is stubbed, so the GitHub API and the PR step are not exercised against live github.com |
| `resume` | Checkpoint plumbing only; does not replay a full queue |
| `report` / `export patch` | Do not re-run verification; pair with `codemend verify` |
| LLM providers | No live-vendor validation, cost enforcement, or Anthropic support |
| `run` | One attempt per eligible finding per invocation; no multi-attempt retry loop |

---

# CodeMend command contract

The proposal (section 5.1) names a command contract. It is implemented in
`src/autofix_os/cli/spec_commands.py` and is additive: the older commands
above still work and now honour the same global options.

| Command | Purpose | Writes source code? |
|---|---|---:|
| `codemend audit PATH` | Run a named audit profile and produce ranked findings | No |
| `codemend plan RUN_ID` | Show the ordered repair plan with risk tier and required checks | No |
| `codemend fix PATH` | Generate and validate candidate patches in an isolated worktree | Worktree only |
| `codemend accept RUN_ID --branch NAME` | Transfer a verified patch to a repair branch | Yes, after approval |
| `codemend reject RUN_ID` | Mark a candidate rejected, optionally removing its worktree | No |
| `codemend history` | List prior runs with their outcome | No |
| `codemend purge` | Preview and remove expired artifacts under the retention policy | Selected artifacts only |
| `codemend github audit OWNER/REPO` | Audit a remote repository | No |
| `codemend github fix OWNER/REPO` | Prepare a repair branch locally; never pushes | Local workspace only |
| `codemend github pr RUN_ID` | Preview a pull request; creates it only with `--create` | Remote write only when permitted |
| `codemend review OWNER/REPO PR` (alias `codemend github review OWNER/REPO PR`) | Preview an advisory changed-line review; with `--publish`, post one batched COMMENT review (walkthrough + inline comments) and a neutral `codemend/review` check run. `--format text\|json\|sarif` | Remote write only with `--publish` |

`report`, `diff` and `verify` accept the alias `latest` for the run id, and
`report --format markdown` produces a Markdown report alongside `text`,
`json` and `sarif`.

`codemend review` also works without GitHub: `--local [--path REPO]` reviews the
working tree (untracked files excluded; use `--staged` for the index) or
`--base REF` for `REF...HEAD`, with no network access and never any writes;
`--max-findings N` caps the reported findings (default 12) and applies to
GitHub mode too.

## Modes and profiles

`--mode` accepts `audit` (read-only), `assist` (candidate patches, no
acceptance), `safe-auto` (unattended acceptance of low-risk repairs only) and
`security` (security scanners only). The former spellings `report`,
`propose` and `autofix` remain accepted.

`--profile` selects a scanner bundle and a failure threshold:

| Profile | Scanners | Fails the run at |
|---|---|---|
| `minimal` | ruff | critical |
| `standard` | ruff, mypy | high |
| `production` | ruff, mypy, bandit, detect-secrets | medium |
| `security` | bandit, detect-secrets | medium |

A profile is a coverage choice. It never widens a permission: budgets,
approval gates and sandbox settings are untouched.

## Budgets and scope

| Option | Effect |
|---|---|
| `--max-attempts N` | Maximum repair attempts per finding |
| `--time-budget 30m` | Wall-clock budget for the run (`s`, `m`, `h`, `d` suffixes) |
| `--file-budget N` | Maximum files changed in one run |
| `--diff-budget N` | Maximum changed lines in one patch |
| `--include GLOB` | Keep findings under these path globs only |
| `--exclude GLOB` | Drop findings under these path globs |

`--include` and `--exclude` filter the findings that are retained and
planned. Scanners still execute repository-wide, because the underlying tools
are repository-oriented.

## Approval

`accept` and `github pr --create` are protected actions governed by the
`[approval]` configuration section:

| Setting | Effect |
|---|---|
| `accept_repairs = "required"` (default) | `accept` needs `--yes` |
| `accept_repairs = "deny"` | `accept` always fails with exit `8` |
| `create_pull_request = "allow"` | `github pr --create` may write to the remote |

`--yes` confirms an action the policy already permits. It never bypasses a
protected-operation rule: a pull request still requires
`approval.create_pull_request = "allow"`.
