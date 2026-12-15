# Changelog

All notable changes to AutoFix OS are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Experimental JavaScript/TypeScript scanner adapters.** `eslint` (fixed
  built-in rule set, `--no-config-lookup` so repository ESLint config is never
  executed) and `tsc` (`tsconfig.json` required, parses `--pretty false`
  TS diagnostics) are registered as experimental scanners; the validated
  matrix stays Python-only until the sandbox image carries Node tools.
  Real-tool tests in `tests/integration/test_js_scanners_real.py` skip when the
  binaries are absent; both were exercised locally (eslint 9.39.5, tsc 5.9.3).
- **Stale review finding resolution.** On a new PR head, inline comments
  whose finding no longer appears in the fresh deterministic review are edited
  to add a `**Resolved**` note while keeping the fingerprint marker. Findings
  in files without a reviewable patch, or hidden only by `severity_floor` /
  `max_comments`, are never resolved.
- **Broader deterministic review rules.** Python AST rules now cover `eval`,
  `exec`, shell execution (`subprocess` with `shell=True`, `os.system`,
  `os.popen`, `asyncio.create_subprocess_shell`), `pickle`/`dill`/`marshal`
  deserialization, unsafe `yaml.load` loaders, disabled TLS verification,
  `tempfile.mktemp`, and mutable default arguments. JavaScript/TypeScript
  rules cover direct `eval`, `new Function`, shell-capable `child_process`
  calls, disabled TLS verification, and `innerHTML`/`outerHTML`/`document.write`
  sinks. Findings carry low/medium/high severities (SARIF derives rule metadata
  from the same registry), and the trusted-main PR workflow was verified live
  on smoke PR #68 with the `codemend/review` check run and inline comment.
- **Review packaging: `[review]` config and a composite GitHub Action.**
  `.autofix.toml` may now set `[review]` (`enabled`, `max_comments`,
  `severity_floor`, `block_on`, `walkthrough`, operator-only `auto_submit`),
  narrowed only by repository policy. `codemend review` honours the section in
  both local and GitHub modes; findings carry severity and `block_on` can make
  the `codemend/review` check fail. `.github/actions/codemend-review/action.yml`
  wraps the trusted-main review job, and `.github/workflows/pr-review.yml`
  dogfoods it with publication still gated on
  `CODEMEND_ENABLE_PR_COMMENTS == 'true'`.
- **Release pipeline with verified sdist/wheel and trusted publishing.**
  `.github/workflows/release.yml` builds on `v*` tags, checks the tag against
  `pyproject.toml`, runs `scripts/verify_distribution.py --smoke-install`
  (artifact contract plus clean-venv install/uninstall), attaches SBOM and
  build provenance, and publishes to PyPI only through the protected `pypi`
  environment using OIDC. Documented in `docs/release.md`.
- **The container path is provable, and the proof is a command.** `autofix
  sandbox build` builds the sandbox image and `autofix sandbox prove --repo
  PATH` runs a repository's own suite inside the container through the same
  preflight and the same executor the repair uses; the exit code is `0` only
  when the suite really ran there. A real repository suite ran inside the
  container on the machine this was built on
  (`tests/integration/test_sandbox_container_real.py`,
  `tests/integration/test_sandbox_prove_real.py`).
- **One tool-version manifest for the host and the image.**
  `scanner-versions.toml` pins the version of every scanner tool; the image
  build verifies that the versions it carries match the manifest
  (`src/autofix_os/sandbox/prove.py`), and `autofix doctor` reports the host's
  tools against the same manifest -- a tool that is not in the manifest is
  reported as unpinned, never as a mismatch.
- **The manifest now anchors the IMAGE, not only the tool versions.** A tag can
  be moved; a digest cannot. `scanner-versions.toml` records the base image's
  `sha256` digest, the derived image is built `FROM <image>@sha256:<digest>`
  so a moved tag cannot change what it installs, a base whose digest does not
  match the manifest is refused with both digests named, the derived image's
  label carries the base digest, and `autofix doctor` compares the local
  image's digest with the manifest's. The manifest is still a parity control
  between the host's tools and the image's -- but the IMAGE it anchors is now
  immutable, not a name.
- **The escape suite grew from nine attacks to seventeen, and one of them
  found a real limit.** The vectors it did not name are now attacked for
  real: a symlink inside the repository pointing at a host path, `/proc` and
  `/sys`, `mknod`, a write through the read-write mount, the bounded scratch
  areas, the bounded lifetime of a run, and the environment beyond the
  allowlist (`tests/integration/test_sandbox_escape_attempts.py`). What got
  through: the MEMORY LIMIT is only approximately enforced by Docker Desktop
  for Windows -- 700 MB against a 512 MB limit survived, while a clear overrun
  is killed. It is named in the threat model, not softened. The CPU quota
  holds.
- **A controlled dependency prefetch, in a container.** `autofix sandbox
  prefetch --repo PATH` resolves a repository's test dependencies in a
  DISPOSIBLE CONTAINER -- the host only orchestrates and never fetches a
  dependency -- into a wheelhouse the judging container installs from with
  `--no-index --require-hashes`; the judging container itself stays
  network-denied, and nothing is downloaded unless the command is asked for it.
  The resolution container sees the wheelhouse and nothing else (the target
  repository is never mounted -- the pins travel in the command line), runs
  non-root with a read-only root, dropped capabilities, no-new-privileges and
  the memory, CPU and process limits, and gets a scrubbed environment: no
  tokens, no cloud keys, no SSH agent, no `PIP_*` configuration. Only strict
  `name==version` pins are resolved and `--only-binary=:all:` means no source
  distribution is ever prepared, so no build backend ever runs. With no usable
  runtime the prefetch refuses with a named error; the host path is an
  explicit opt-in (`sandbox.prefetch_on_host`) and the result, the manifest
  and the command's output all say when it was taken.
- **A derived sandbox image that carries the repository's dependencies.**
  `autofix sandbox build-image --repo PATH` builds FROM the configured base
  image and installs the prefetched wheelhouse with `--no-index --find-links
  --require-hashes`, so the build needs no network and the image carries the
  scanner tools AND this repository's dependencies. The judging run then needs
  no virtualenv, no bind mount and no writable area -- the image IS the
  environment -- and the report names the image it used. The image is labelled
  with the repository, the base and the lock's digest, so it is never a shared
  mutable tag, and `autofix doctor` reports it.
- **The container boundary is attacked now, not only exercised.** Nine real
  escape attempts run against the real container through the production broker,
  each asserted to have failed: the host's filesystem outside the mount, the
  runtime's control socket, running as root, writing into the image
  filesystem, the network, the operator's environment, escaping onto the host,
  the memory limit, and a container left behind
  (`tests/integration/test_sandbox_escape_attempts.py`). Every attempt must
  reach the container before its refusal is checked, so a container that
  failed to start cannot pass vacuously, and the suite skips with an explicit
  reason when no daemon answers. One honest finding: Docker Desktop for
  Windows enforces the memory limit only approximately, and that is stated
  rather than papered over.
- **Baseline-vs-candidate test comparison** (`CodeMend.md` section 6.6 step 7
  and section 9.3). The judging pytest run now happens twice -- against the
  pristine base tree and against the candidate -- and the verdict is decided from
  per-test ids, not a single exit code. Only *candidate-introduced* failures
  reject a patch; pre-existing failures are named in the check output and
  persisted in `verification_checks.baseline_result`, instead of each of them
  silently making every repair impossible. An unavailable baseline is
  `inconclusive`, never `verified`. No retries: a failure is reported once.
  The comparison keys on the test *file* (not the rootdir module path), a test
  that is present in the baseline but missing from the candidate is named and
  fails the gate, a pytest collection error (exit `2`) counts as a pre-existing
  base failure rather than a candidate regression, the baseline is computed
  once per base commit, and the report now surfaces the baseline and candidate
  detail next to the verdict.
- **Run-level records** (`CodeMend.md` section 14.1): `analysis_runs.policy_digest`
  (SHA-256 of the effective redacted policy, also in every report format), and the
  `plans`, `approvals` and `commands` tables with a single writer
  (`persistence/run_records.py`). A replan *appends* a plan version and never
  edits the failed one; an approval is bound to the digest of the exact patch it
  covers and a mismatching patch is refused (exit `8`); executed commands are
  stored as a normalized argv list with a bounded, redacted excerpt. The
  refusal is now proven end to end (library and console entry point), the SARIF
  report carries the run's policy digest, and a verified patch that belongs to
  a different repair attempt is refused instead of applied.
- **REPLAN is wired into the live flow.** `RunStateTracker` was dead code; the
  repair flow now drives it (`triage -> plan -> apply_candidate -> verify ->
  rejected -> replan -> plan`) and resumes at the state the scan already
  reached rather than replaying stages it never performs. Stages the flow does
  not implement (`approval_required`, `report`) are absent rather than faked.
  The scan records the states it really performs (`created`, `precheck`,
  `discover`, `baseline_scan`) and the repair continues that walk. The whole
  walk is persisted as an audit event, and `attempt_cap` is a real stopping
  rule: at the cap the walk ends `rejected` with a named reason and appends no
  further plan version.
- **`--no-model` is a real deterministic path.** It now sets `llm.provider =
  none` and constructs a `NullLLMProvider` that refuses to answer, instead of
  standing the `FakeLLMProvider` test double in as if it were a model. A finding
  with no applicable deterministic fixer ends `unresolved` with a named reason
  and exit code `5`. `FakeLLMProvider` stays importable for tests and is
  unreachable from the runtime path. The same semantics now hold on the CLI
  flow: no model call, no fabricated diagnosis (`assessment = "not_run"`,
  `model_assistance = "disabled"`), the deterministic fixers still run, and no
  plan row is written because nothing was planned. `llm.provider` now defaults
  to `none`, so a run without a configured provider never fabricates one, and
  `[provider] enabled = false` resolves to `none` rather than to a test
  double.
- **`repair_executor` uses the sandbox execution seam.** The legacy repair slice
  ran the repository's test suite as a bare host subprocess; it now resolves the
  operator's configuration, runs the fail-closed preflight *before* creating a
  worktree, and executes tests through `sandbox/executor.py` with the same
  hardened argv as the verification engine.
- **Audit hash chain.** `audit_events.prev_hash` / `entry_hash` form a
  tamper-evident chain per repository; `autofix doctor` reports the first broken
  link. An anchor row (event count + head hash) is written in the same
  transaction as each event, so a deleted tail or a wiped table is now reported
  as not-ok instead of as an intact chain. Tamper-*evident*, not signed -- a
  database writer can recompute the chain and the anchor. That limit is stated
  in `SECURITY.md`.
- **`policy.protected_paths` and `policy.allow_binary_changes` are enforced.**
  Both were parsed and silently ignored. The configured protected list now applies
  in addition to the built-in core set (configuration can only tighten), and a
  malformed entry is rejected at load. Binary additions are rejected unless the
  operator sets `allow_binary_changes` *and* names the extension in the new
  `policy.allowed_binary_extensions`; the binary decision is made from the
  changed files' bytes, not from git's textual rendering. The core set is a
  floor: the test-runner configurations and the pytest-shadowing files can
  never be modified by a repair patch, whatever the operator sets.
- **Prompt-injection framing.** Repository and tool content is emitted inside a
  nonce-delimited untrusted-data block, with trusted policy before it and the
  task after it, instead of being concatenated into an instruction position.
- **Remote base revalidation before publication.** Publishing now re-checks the
  remote base ref with `git ls-remote`; if the base advanced the patch is marked
  stale and publication is refused (exit `5`). An unverifiable remote refuses
  too. The remote and push URLs are validated (a URL starting with `-` is
  refused) and passed after a `--` separator. The revalidation is covered
  against a local bare remote; no live GitHub account was used.
- **RepoFixOS command contract** (proposal `CodeMend.md` section 5.1):
  `audit`, `plan`, `fix`, `accept`, `reject`, `history`, `purge`, and the
  `github audit` / `github fix` / `github pr` trio. The older commands still
  work and now honour the same global options.
  See [`docs/cli-reference.md`](docs/cli-reference.md).
- Operator-facing mode vocabulary `audit | assist | safe-auto | security`
  and the named audit profiles `minimal | standard | production | security`.
  The former spellings `report`, `propose` and `autofix` remain accepted.
- Risk tiers `R0`-`R4` with an explicit unattended-acceptance rule: only
  `R0` and `R1` may be accepted without a human.
- Run-level lifecycle state machine
  (`src/autofix_os/orchestration/run_state_machine.py`) with illegal-transition
  rejection, and a replan that preserves earlier failures.
- Global options `--config`, `--provider`, `--model`, `--no-model`,
  `--offline` and `--yes`; per-command `--profile`, `--max-attempts`,
  `--time-budget`, `--file-budget`, `--diff-budget`, `--include` and
  `--exclude`.
- `repofix` console script (the canonical name; `autofix` still works).
- Markdown reports (`--format markdown`) and the `latest` run alias for
  `report`, `diff` and `verify`.
- `[approval]` configuration section and the `accept` / `github pr --create`
  approval gates, with exit code `8` when an approval is missing.
- `OpenCode` CLI provider adapter (`src/autofix_os/llm/opencode.py`):
  argument-array invocation, prompt redaction, timeout and output caps, and
  no silent fallback to a mock provider.
- Configuration sections from the proposal: `[general]`, `[git]`,
  `[approval]`, `[provider]`, `schema_version`, and the protected/blocked
  path lists. See [`docs/policy-reference.md`](docs/policy-reference.md) and
  [`examples/codemend.toml`](examples/codemend.toml).

### Fixed

- **The docs claimed the resolution container could reach the package index
  "and nothing else". It cannot.** Docker's bridge network has no per-host
  restriction: measured on this host, the resolution container reached the
  index, an unrelated host and a raw IP alike. The claim was false, so the
  truth is now written in the code and in the docs: the resolution container's
  network is UNRESTRICTED, and what bounds it is that the only command it ever
  runs is the pip invocation we build (our parsed pins, the operator's index,
  `--only-binary=:all:`, so nothing is ever built), that it carries no
  credentials, sees no host filesystem except the wheelhouse, has a read-only
  root, runs non-root with every capability dropped and is disposable. The one
  posture with no egress at all is `sandbox.network = "disabled"`, where the
  prefetch refuses outright; an operator who needs the egress restricted to
  one host must enforce it outside the container (a private index they
  control, or a firewall on the host that runs the resolution)
  (`tests/integration/test_prefetch_egress.py`). The prefetch's manifest and
  lock now also record the index the bytes came from, and a non-TLS index is
  refused by name.
- **The scan path degraded to the host and said so only in a log line.** When the
  configured container runtime could not be honoured, the scan ran the scanner
  tools on the host and reported the result as if it had run isolated. The
  degradation is now RECORDED: the result carries `scanner_runtime`
  (`container` or `host`) with the reason, and the summary names the runtime --
  a host-executed scan can no longer read as an isolated one. The runtime is a
  fact about the run, not a coverage gap: a gap would make the scan
  "incomplete" for something that is not a scanner, so a scan that ran on the
  host is still a complete scan. The scan itself is not refused: a scan only
  reads the repository, and the REPAIR path -- which executes repository code
  -- still refuses with a named `SandboxError` (exit `9`) when the sandbox
  cannot be honoured (`src/autofix_os/application/scan_service.py`,
  `tests/unit/test_scan_host_fallback.py`).
- **A slow Docker daemon looked like a broken one.** The runtime probes allowed
  10 s for `docker info` and 15 s for an image lookup; a cold Docker Desktop
  took 39 s here, so a working runtime was declared unusable. The probes now
  allow 60 s and 30 s, as named constants.
- **The secret scan could not read the pull request.** The workflows grant the
  token `contents: read` only, and the gitleaks action reads the PR's commits
  to scan the change: the job failed on a 403 that had nothing to do with a
  leak. The secret-scan job now also gets `pull-requests: read`.
- **The CI acceptance gate was a no-op, and now runs the real tools.** The
  Phase 2 acceptance step ran the module without the network gate, so every
  test skipped and the step passed without proving anything. The step now sets
  `AUTOFIX_NETWORK_TESTS=1` (pip-audit resolves the fixture's packages and
  reads an advisory database) and `AUTOFIX_PHASE2_REQUIRED=1`, and asserts that
  the summary reports passed tests and no skips
  (`.github/workflows/ci.yml`). A required gate that cannot run now FAILS the
  job instead of skipping it
  (`tests/integration/test_phase2_gate_required.py`), so a missing
  precondition is never reported as a clean run. The wheelhouse was never an
  enabler -- it makes the packages resolvable offline, but the advisory lookup
  still needs the network -- so the skip message now says so.
- **The Phase 2 acceptance gate skipped for the wrong reason.** Its message
  said the scanner binaries were missing when every one of them was installed;
  the real condition is the network gate (pip-audit reads an advisory
  database). The message now names the condition that actually applies, and
  the gate pins the host runtime -- the container denies network, so pip-audit
  cannot do its job in there, and the containerised matrix is a different gate
  (the real-container tests).
- **The scanner output cap was inert, and a cut report was blamed on the tool.**
  The runner cut a child's output at a hard-coded 1,000,000 bytes -- in the
  middle of a JSON document -- and the adapter reported "malformed-output": the
  tool did not print garbage, the report was truncated. A real scan of this
  repository produced 2.25 MB of bandit JSON, and the operator's configured
  `scanners.max_output_bytes` never applied on that path at all. The declared
  cap is now the one that applies (it reaches the adapter, the runner and the
  container), a cut report is flagged as truncated rather than malformed, and a
  truncated report makes the run incomplete (exit `4`) instead of a tool
  failure.
- **The evidence excerpt could point at another finding's record.** The locator
  identified a finding by path and line, so two findings on the same line
  (ruff reports `F401` and `EXE002` on row 1) made the excerpt for one show
  the other's record. The locator now carries the rule id and the tool's own
  record id, the resolution matches on (path, rule id, line), a locator written
  before this still resolves as it did, and a record the artifact does not hold
  resolves to "not resolvable" instead of to somebody else's record.
- **A child process could make the tool act on half the truth.** Subprocess
  output was captured in text mode with the locale encoding, so one byte the
  locale cannot decode (cp1252 on Windows) killed the reader thread: the
  exception never reached the caller, the captured output was silently
  truncated, and the exit code still looked like a success. It was observed
  for real: `autofix sandbox build` reported "Built sandbox image: ..." while
  its reader thread had already died. Every captured-output call now decodes
  explicitly (utf-8 with replacement), and the container broker writes the
  child's output to a file and decodes the tail.
- **The container could not start any command on Windows.** The broker passed
  the *host* PATH into the container, which replaced the image's own PATH, so
  `python` was not resolvable and the init could not exec it
  ("[FATAL tini (7)] exec python failed: No such file or directory"). Every
  container run failed with exit 127; the path had never actually been
  exercised. The host PATH is no longer passed -- the image's PATH applies,
  and the operator's directory layout no longer leaks into the container.
- **The sandbox image could not be built.** `python:3.11-slim` ships no
  shadow-utils, so `useradd` was missing and the build failed. The image now
  installs the `passwd` package first and creates uid/gid 1000, reusing an
  existing one when the base image already has it.
- **A build that produced no image reported success.** The build now verifies
  that the image is present afterwards and fails with a named error when it is
  not; the build log is bounded to its last 4000 characters.
- **A collection error in the container was reported as a failing suite.** The
  proof now separates the pytest exit codes: `0` is proven, `1` is a suite that
  ran and failed, and `2`/`3`/`4`/`5` are a suite that could not run in the
  image (collection error, internal error, usage error, nothing collected) with
  a reason that says so.
- **A missing chain key was an error on a database with nothing to verify.**
  The doctor now reports a warning when no keyed event exists (the key is
  created with the first keyed event, so there is nothing that could have been
  forged) and keeps the error when a keyed chain or an anchor exists.
- **The container path had no operator-facing proof.** `autofix sandbox build`
  builds `autofix-sandbox:scanner-tools` from `docker/sandbox-image/Dockerfile`
  (a missing CLI or daemon is a named failure with exit `9`, never a silent
  success), and `autofix sandbox prove --repo PATH` runs a repository's own
  suite inside the container through the same preflight and the same executor
  the repair uses, reporting image, runtime, command, exit code and verdict.
  The doctor names both commands.
- **A repository's own conftest could silence the suite.** The judging
  comparison used the failing set only, so a candidate that made a test vanish
  (skip, xfail, or a collection drop) read as "newly passing". The comparison
  now uses the collected test map (id -> outcome): a test the baseline ran that
  the candidate does not collect, or that the candidate skips where the
  baseline had it pass or fail, is a named regression that fails the gate.
- **The provider transport was only exercised with a mock.** A loopback
  OpenAI-compatible server now proves the real HTTP path: the redacted context
  and the schema instruction in the request, the response parsed and
  schema-validated, the typed errors for a malformed body, the consent gate
  sending no request at all, and no key in the audit metadata.
- **The publication push was only exercised through the gate methods.** The
  real publish flow now runs against a local bare remote: the branch really
  lands with the expected commit, the push is not forced, the default branch is
  refused, and a moved remote base is refused as stale.
- **A repair could be graded by the patch under review.** The judging pytest run
  inherited the repository's own `pytest` module path: a patch that added a
  root-level `pytest.py` shadowed the real runner, and the fake wrote a passing
  JUnit report that the verifier read as "all green". The judging argv now runs
  with `-P` (no implicit cwd on `sys.path`), pins `--rootdir` to the worktree,
  sets `pythonpath=.` explicitly and drops `PYTHONPATH` from the child
  environment.
- **A pre-existing collection error made every repair impossible.** pytest exit
  code `2` was outside the usable-exit set, so one unimportable module in the
  base tree made the baseline unreadable (`inconclusive` forever) and a
  candidate-side collection error was treated as a candidate regression. Exit
  `2` with a readable report is now a usable baseline and the collection error
  is attributed to the base, not to the patch.
- **A test that disappeared from the candidate read as a pass.** The comparison
  compared failing sets only, so a candidate that made a failing test vanish
  (skip, xfail or removal) looked "newly passing". Test ids now key on the test
  file, the executed id sets are compared, and a test present in the baseline
  but missing from the candidate is named and fails the gate.
- **The baseline run polluted the tree it graded.** Artifacts the suite wrote
  (`coverage.xml`, `.hypothesis`) tripped the "unexpected files changed" check
  and the patch-apply check. The graded worktree is cleaned after the baseline
  run, a stale baseline worktree is removed before one is created, and the
  baseline is computed once per base commit per run instead of once per
  attempt.
- **The verification report hid the comparison.** `baseline_result` was stored
  but never surfaced. The attempt payload and the repair result now expose the
  baseline and candidate detail (sanitized and truncated) next to the verdict.
- **The no-model path had two meanings.** The CLI flow refused to repair at all
  under `--no-model` while the legacy executor ran the deterministic fixers.
  `--no-model` is now one behaviour on both flows: no model call, no fabricated
  diagnosis, the deterministic fixers run, and a finding no fixer covers ends
  `unresolved` with the named reason and exit code `5`.
- **The test double was the runtime default.** `llm.provider` defaulted to
  `mock`, so a run without a configured provider fabricated a 0.95-confidence
  diagnosis. The default is now `none` (no model) and the test double is
  reachable only by asking for it.
- **A refused sandbox exited `1`.** `SandboxError` carried the internal-error
  code, leaving the dedicated sandbox code unreachable. It is now exit `9`.
- **`attempt_cap` never stopped anything.** The attempt number was a literal
  `1`, so the cap comparison always passed and a rejected attempt could append
  plan versions without bound. The attempt number now follows the persisted
  attempts, and at the cap the walk ends `rejected` with a named reason and
  without a new plan version.
- **A verified patch from another attempt could be applied.** The approval is
  bound to a patch digest, but the apply path looked up "the newest verified
  artifact" and "the newest plan" independently. The patch must belong to the
  plan's own repair attempt now; a mismatch is refused with exit `8`.
- **The migration could not be applied to a real database.** The application
  builds its schema with `ensure_schema`, not alembic, so a database may be
  partially self-healed; the head revision called `add_column`/`create_table`
  unguarded and `alembic upgrade head` raised `duplicate column`. Every step is
  guarded now, the newest revision adds the three foreign keys the ORM
  declares (with the ORM's `ondelete` actions), and an alembic-built database
  matches the ORM metadata exactly.

- `RepairService` attempted two transitions the state machine forbids:
  `patching -> unresolved` (no patch could be generated) and `patching ->
  rejected` (the diff policy refused the patch). Both crashed the run with a raw
  `ValueError` instead of returning the non-repair or raising the policy error.
  Both edges are now legal and commented.
- `RepairService`'s diff pre-check built a bare `DiffPolicy()`, so the operator's
  `policy.protected_paths` were ignored on that path; it now builds the policy
  from the effective configuration.
- A repair under `--no-model` crashed in the CLI: the flow asked the null
  provider for a diagnosis and the provider raised. It now stops as an explicit
  `unresolved` result before any model call, writing no plan row.
- A repository whose base already has failing tests can now be repaired: the
  comparison distinguishes its pre-existing failures from ones the candidate
  introduced, instead of treating every red test as a candidate regression.
- `git_adapter.get_head_sha` returned `bytes`, which broke JSON
  serialisation of every run record and made the verification engine compare
  a bytes SHA against a str base commit -- so every candidate patch was
  judged stale and the system could never produce a verified repair. Git
  helpers now always return text.
- The provider prompt path used a private five-pattern secret list while the
  artifact path used the canonical fourteen, so seven of nine canary secrets
  reached the provider in the clear. There is now one shared pattern list and
  one redaction marker (`[REDACTED]`).
- The diagnosis engine joined a finding path onto the repository root, so an
  absolute path or a symlink could copy a host file into the provider prompt.
  Paths are now validated with `safe_relative_path`.
- The legacy repair executor ran the repository's pytest without overriding
  the repository's own pytest configuration, so `addopts = --collect-only`
  could produce a "verified" repair with no test executed. It now uses the
  same collection overrides as the verification engine and fails when no test
  ran.
- The legacy HTTP API granted the `admin` role to any unauthenticated caller
  and accepted role names as passwords. It is now closed by default and the
  development posture requires `AUTOFIX_DEV_AUTH=1`.
- Unknown configuration keys were silently dropped, so a `protected_paths`
  entry looked enforced while doing nothing. Unknown keys are now rejected.

### Added

- Terminal-first CLI (`autofix`) with `version`, `init`, `doctor`, `scan`,
  `run`, `status`, `runs`, `findings`, `repair`, `resume`, `cancel`, `diff`,
  `verify`, `report`, `apply`, `logs`, `clean`, `export patch`,
  `backup create`, `backup restore`, `db check`, `github auth status`,
  `github repos`, `github scan`, `github publish`, `sandbox build`,
  `sandbox prove`, `sandbox prefetch`, `config show`,
  `config validate`, `policy show` and `policy validate`.
  See [`docs/cli-reference.md`](docs/cli-reference.md).
- Global options `--no-color`, `-q/--quiet`, `-v/--verbose`, `--debug`,
  `--json`.
- Validated Phase 2 scanner matrix (`phase2.python.v1`): ruff, mypy, bandit,
  pip-audit, detect-secrets, proved end to end against the real installed
  binaries by `tests/integration/test_phase2_real_scanners.py`.
- Seven additional experimental adapters (secrets-regex, Semgrep, Gitleaks,
  Trivy, Checkov, Pyright, OSV-Scanner) behind the same adapter contract, with
  aliases and capability-based reporting.
- Independent `VerificationEngine`
  (`src/autofix_os/verification/engine.py`): patch integrity (SHA-256), base
  freshness, patch apply, diff policy, workspace check, syntax, tests,
  originating-scanner rescan, secret rescan and new high/critical findings.
  A generated patch is not `verified` until the gate passes.
- Real `autofix verify` command that re-runs verification from a fresh
  worktree against the stored patch artifact (exit `5` unless verified).
- One execution seam for repository-controlled commands
  (`src/autofix_os/sandbox/executor.py`): `ProcessExecutor` (host, explicit
  trusted-local opt-in) and `ContainerExecutor` (disposable Docker container).
  Repository tests, `py_compile` and the patch-generation `ruff` calls run
  through it; `RepairService` no longer imports `subprocess`.
- Fail-closed repair sandbox preflight
  (`src/autofix_os/sandbox/preflight.py`): `docker` is accepted only when the
  CLI resolves, the daemon answers and the configured image is present;
  otherwise repair refuses before any side effect and names the missing
  precondition. `"process"` remains an explicit trusted-local opt-in.
- Real OpenAI-compatible LLM provider
  (`src/autofix_os/llm/openai_compat.py`) with consent gate, redacted context,
  JSON schema validation, typed errors and bounded retries. Provider is built
  lazily, so a bad `[llm]` section does not block scan-only runs.
- Real GitHub publication (`github/publish.py`, `github/runner.py`): isolated
  clone, dedicated `autofix/...` branch, non-force push, draft PR by default,
  durable + remote idempotency, redacted output, no auto-merge or deploy.
- Backup and restore (`src/autofix_os/application/backup_service.py`): WAL-safe
  `VACUUM INTO` snapshot, checksummed manifest, atomic verified restore, and
  `db check` for integrity/foreign keys/WAL/artifact checksums.
- `logs --follow` polling of durable audit events; scanner subprocesses now run
  in a new process group/session and are killed as a tree on timeout.
- Git worktree isolation for repair attempts; the user's active working tree is
  never modified by a repair attempt.
- Diff policy, patch application, checksummed artifacts, audit events and
  idempotency keys.
- Documentation set: `README.md`, `docs/supported-matrix.md`,
  `docs/architecture.md`, `docs/threat-model.md`, `docs/security.md`,
  `docs/operations.md`, `docs/backup-restore.md`, `docs/cli-reference.md`,
  `docs/github.md`, `docs/llm.md`, `SECURITY.md`, `CONTRIBUTING.md`, `LICENSE`.

### Security

- **A suite that proves nothing can no longer be certified.** The judging run
  pins the collection patterns (`-o python_files=... -o python_classes=... -o
  python_functions=...`), so the set of tests the suite should contain is
  computable statically. A test file that defines tests but contributes fewer
  collected ids than it defines -- the signature of a `conftest.py` that skips
  or drops part of the suite -- makes the verdict `inconclusive` with a named
  reason (the file and the counts), never `verified`. The candidate may not
  collect fewer than the baseline did.
- **The scanner tools follow the sandbox runtime.** They used to run on the host
  whatever `sandbox.runtime` said. A context-local seam
  (`src/autofix_os/sandbox/seam.py`) routes the scanner choke point
  (`scanners/broker.py::run_command`) through the executor when a sandbox
  runtime is in force and refuses (exit `9`) instead of falling back to the
  host. The seam resets on exit, including on an exception, so a scan that
  follows a repair in the same process is never captured by it. The sandbox
  image (`docker/sandbox-image/Dockerfile`, `autofix-sandbox:scanner-tools`)
  carries ruff, mypy, bandit, detect-secrets, pip-audit and pytest, and a tool
  the image lacks is reported as unavailable, never as clean.
- **The audit chain is keyed.** `entry_hash` is HMAC-SHA256 under a key that
  lives outside the database (`<config dir>/audit-chain.key`, or the
  `AUTOFIX_AUDIT_KEY` override), and the anchor is keyed too, so a writer with
  database access but no key can forge neither. A missing key is reported as
  "unverifiable" with a named reason, never as a pass; rotation is "prepend the
  new key, keep the old one". The chain shows *that* the rows were written by
  someone who held the key, not *who* wrote them.
- **Protected paths are now a floor, not a suggestion.** `tests/**`,
  `conftest.py`, `.github/workflows/**`, the test-runner configurations
  (`pyproject.toml`, `pytest.ini`, `tox.ini`, `setup.cfg`) and the
  pytest-shadowing files (`pytest.py`, `pytest/`, `sitecustomize.py`,
  `usercustomize.py`) can never be modified by a repair patch; only the
  operator's own `policy.protected_paths` can be relaxed by
  `policy.forbid_protected_path_edits = false`. Matching is case-folded on both
  sides (`SECURITY.md` was never matched before), and a malformed configured
  entry is still rejected at load.
- **A path the parser could not see was a path the rules could not protect.**
  `extract_affected_files` only understood a literal `+++ b/`, so git's
  C-quoted form (`+++ "b/tests/x.py"`) and a tab-separated timestamp hid the
  new path, and a rename visible only in the `diff --git` header was invisible.
  One shared parser now handles every shape, and the diff policy and the binary
  policy both use it.
- **Binary detection trusted git's rendering.** Git prints a file without a NUL
  byte as text, so a blob of high bytes behind a `.py` name passed
  `allow_binary_changes = false`. The changed files' bytes are inspected now
  (NUL, invalid UTF-8, printable ratio).
- **Truncating the audit log was invisible.** The chain verified the links it
  could still see, so deleting the newest events - or every event - reported an
  intact chain. An anchor row (event count + head hash) is written in the same
  transaction as each event, and `autofix doctor` reports a mismatch as
  not-ok. The chain stays tamper-*evident*, not signed.
- **Publication accepted a hostile remote URL.** The push/remote URL was passed
  to git without validation. A URL that starts with `-` is refused, and the
  remote URLs are passed after a `--` separator.
- **Extended-length paths bypassed the system-path guard.** `\\?\` and `//?/`
  prefixes are refused by `validate_repo_path`.
- **The `opencode` provider inherited the operator's environment.** Its child
  processes run with the positive environment allowlist and a neutral working
  directory now, so the model CLI cannot read the operator's credentials.
- **The scanner rescan follows the operator's runtime like everything else.**
  It runs inside the container when the container runtime is in force, through
  the same context-local seam as the other scanner tools
  (`src/autofix_os/scanners/broker.py:206`); under the explicit `process`
  runtime it runs the operator's own scanner binaries as host subprocesses. The
  image carries the scanner tools, so a scanner run in the container is a real
  run of them.

- Repository policy files are now an allowlist, not a denylist, and can only
  narrow the operator's posture: `policy.allowed_repair_categories` is
  intersected, `policy.require_regression_test` and
  `policy.forbid_protected_path_edits` are tighten-only, and every other key -
  including `scanners.tool_paths`, `policy.mode`, `risk_tier_allowlist`,
  `failure_severity_threshold` and all `sandbox.*`, `llm.*`, `github.*`,
  `resources.*`, `logging.*` and `storage.*` settings - is dropped. The
  caller's dict is no longer mutated. `autofix run --policy PATH` is filtered
  through the same allowlist.
- Subprocess children now receive a positive environment allowlist (27 names)
  plus `NO_PROXY=*` and `NO_COLOR=1` instead of a filtered copy of the parent
  environment. `PYTHONPATH` is deliberately dropped, and credential carriers
  (`AWS_PROFILE`, `SSH_AUTH_SOCK`, `GIT_SSH_COMMAND`, `KUBECONFIG`,
  `DOCKER_CONFIG`) no longer reach scanner or tool children.
- The config and runtime redactors share one pattern list, extended to cover
  AWS secret access keys, Google `AIza...` keys, `npm_...` tokens, Azure SAS
  `sig=`, JWTs, database-URI userinfo, `github_pat_...` and `Bearer` tokens.
- Container mounts are validated component-wise on the resolved path: `.ssh`,
  `.aws`, `.azure`, `.kube`, `.gnupg`, `.docker`, any `*.sock`, Windows named
  pipes and `.config/gcloud` are refused, and caller `env_overrides` are
  scrubbed like the host environment before being passed with `-e`.
- A repair patch may no longer *modify* a protected path (tests, CI workflows,
  `SECURITY.md`, lint/type config, `.autofix.toml`) when
  `policy.forbid_protected_path_edits` is true; previously only deletion was
  guarded, so a patch could rewrite the tests that graded it.
- `autofix apply` refuses unless persisted evidence says verified: the patch
  artifact and attempt are `verified` and the finding is `repaired`.
- `validate_repo_path` refuses protected system locations (Windows directory,
  System32, Program Files, ProgramData, drive roots, `/etc`, `/usr`, `/bin`,
  `/sbin`, `/lib`, `/boot`, `/dev`, `/sys`, `/proc`, `/root`, `/var`, the user
  home root and the AutoFix state/config directories) by resolved,
  component-wise comparison; an ordinary nested checkout is still accepted.
- **The run lifecycle is a guarded state machine** (`CodeMend.md` section 6).
  Every edge declares the actor roles and operating modes allowed to cross it
  and the evidence that must be re-verified at the instant of the crossing: the
  effective policy digest, version and summary, the sandbox probe, and the base
  commit. A missing or changed value refuses the transition, records a
  `run_transition_refused` event in the audit chain, and stops the run; an edge
  without a declared guard is a start-up error, so a new edge cannot be walked
  without naming who may walk it. The acceptance path (`accept`, `apply`) now
  crosses the guarded edge before the repository is touched: a policy revoked
  between the repair and the acceptance, a second operator accepting a patch
  somebody else approved, and a base commit that moved are all refusals, not
  branches.
- **Provider output is validated at the adapter boundary** (`CodeMend.md`
  section 8.1). The completion must be one JSON object that matches the
  expected model exactly: unknown fields are rejected instead of dropped, a
  value that only validates after a coercion is a rejection, and a payload that
  tries to approve or verify its own patch, choose a filesystem root or
  worktree, change policy or configuration, or run a shell command is rejected
  wherever it appears. The output is bounded in bytes and tokens before it is
  parsed, transport failures are retried with backoff, and a health check
  reports readiness. A contract violation degrades to the deterministic
  `--no-model` path with the reason reported with the run, never partially.
- **Scanner plug-ins have a runtime contract** (`CodeMend.md` section 9). A
  plug-in is checked when it is loaded -- a name, a parser contract version, a
  version (a method, a string or none), an applicability check
  (`is_applicable()` or `is_available()`), `run()`, and a `ScannerSpec` whose
  `scanner_id` matches that name -- and a contract-version mismatch is refused
  with both versions named. Every result is validated again on arrival: a
  malformed result is an explicit scanner error, never an empty finding list
  that reads as clean, and one broken plug-in no longer aborts the scan or
  suppresses another plug-in's findings.
- **Scanner tools follow the operator's runtime, scoped to the operation.**
  See *Known gaps and limitations*.
- **The repair flow crosses the guarded edges too** (`CodeMend.md` section 6).
  `PLAN -> APPLY_CANDIDATE`, `APPLY_CANDIDATE -> VERIFY` and
  `VERIFY -> ACCEPTED_CANDIDATE` now carry a transition context, so a policy
  revoked mid-run, a base commit that moved and an unusable sandbox stop the
  repair with their own exit code and a `run_transition_refused` event in the
  audit chain -- instead of being discovered later, at the acceptance.
  `PLAN -> APPLY_CANDIDATE` is the candidate edge (it produces the patch in a
  disposable worktree and does not touch the operator's branch), so `assist`
  may cross it; the acceptance edge stays operator-only.
- **The CLI repair path degrades visibly on a provider contract violation.**
  It now catches the violation, names the reason and falls back to the
  deterministic path, exactly like the HTTP repair path; the plan row is still
  written and the run-state walk still advances.
- **`repofix doctor` asks the provider for its health.** The adapter's
  `health_check()` is consulted instead of only the configuration, so a
  provider that is configured but not usable (a missing CLI, a missing key, no
  consent) is reported as a warning rather than `ok`.
- **The legacy secret rescan cannot report a failed scan as a pass.** The
  adapter is built through the registry, so the plug-in contract applies, and
  the verdict follows the result status: a scan that did not complete is
  inconclusive, a failed scan is a failure, and only a completed scan without
  a secret finding passes. An adapter that raises is a failed check, not a
  crash.
- **The acceptance path fails closed without a configuration.** A service
  built without the effective policy refuses the acceptance with a named
  error and an audit event, before the repository is touched; there is no
  adjacency-only acceptance and no silent opt-out.

### Fixed

- Verification integrity: a patch that rewrites the tests that grade it is now
  rejected; a terminal task state (`cancelled`, `timed_out`) is no longer
  overwritten by a verification outcome; the origin-scanner rescan requires the
  rule to be less frequent than the recorded baseline, so moving it to another
  file is not a fix; and unknown ids in `scanners.enabled` make the
  new-findings check inconclusive instead of not-applicable.
- Patch generation is scoped to the finding's own file (`ruff check --fix
  <file>` / `ruff format <file>`), so a repair cannot reformat unrelated files;
  `evaluate_diff_policy` receives the worktree and enforces path containment.
- Windows patch application no longer corrupts line endings: `git apply`
  receives bytes, the worktree is checked out with
  `core.autocrlf=false`/`core.eol=lf`, and an existing branch is never
  overwritten.
- Worktree creation no longer deletes a branch unconditionally: only an
  `autofix/*` branch at the same base that is not checked out is reclaimed, and
  `remove_worktree` refuses directories AutoFix did not create.
- `doctor`'s Sandbox / Repair Execution row reports PASS (image name in
  `details`) when the container runtime is usable, ERROR naming the missing
  precondition when it is not, and WARNING for the explicit `process` runtime.

### Known gaps and limitations

This section is deliberately explicit. Spec section 19 item 5 forbids
describing a capability as working when it was not run and tested.

- **Container execution is provable on demand, and it was proven on the machine**
  **this was built on.** `autofix sandbox build` builds the image and
  `autofix sandbox prove --repo PATH` runs a repository's own suite inside the
  container through the same preflight and the same executor the repair uses
  (exit `0` only when the suite really ran there). With a daemon present the
  real-container integration tests run instead of skipping. The limit that
  remains: the image denies network and the root filesystem is read-only, so it
  can only judge a repository whose test dependencies are already inside it; a
  project with its own dependencies needs an image that carries them or an
  explicit prefetch step, and the proof says "the suite could not be collected
  inside the image" rather than pretending the suite ran. A second, smaller
  difference: inside a container on Docker Desktop for Windows, bind-mounted
  files are seen as executable, so ruff reports `EXE002` there and not on the
  host -- a scan's finding set is therefore runtime-dependent, and the report
  says which runtime produced it.
- **The container boundary has not been adversarially attacked.** The proof
  above is functional: the image was built and a real suite ran inside it, but
  no escape attempt was made against the boundary, so the isolation claim is
  not proven adversarially. The dependency prefetch resolves on the host, where
  the network and the operator's environment are; the container itself stays
  network-denied, and the image carries the tool set, not a project's
  dependencies.
- **The scanner matrix follows the operator's runtime.** The seam that carries
  the runtime into the scanner broker is context-local: installed for the
  scanner run, removed again on the way out, so a later scan in the same
  process is never captured by it (the earlier process-wide seam made a scan
  that followed a repair silently lose its checks, and was reverted). A runtime
  that cannot run a tool reports it as a coverage gap rather than a clean
  result. The default image is now `autofix-sandbox:scanner-tools`
  (`docker/sandbox-image/Dockerfile`), which carries ruff, mypy, bandit,
  detect-secrets, pip-audit and pytest; an operator who wants the matrix inside
  the container builds that image, and a runtime that cannot be honoured at all
  refuses with exit `9` instead of falling back silently.
- **Live GitHub publication was still not exercised.** The push is now proven
  over a real transport against a local bare remote
  (`tests/integration/test_github_publish_local_push.py`: the branch really
  lands, the push is not forced, the default branch is refused, a moved base is
  refused as stale), and only the `gh` CLI boundary is stubbed. The GitHub API,
  the PR step and the real `gh` behaviour (auth, rate limits, output) remain
  unproven; no live repository or PR was created.
- **The real LLM provider is now exercised over real HTTP.** A loopback
  OpenAI-compatible server proves the transport, the redaction, the schema
  validation, the typed errors and the consent gate
  (`tests/integration/test_llm_provider_live_loopback.py`). No live vendor
  account was used, so vendor-specific behaviour is still unverified and
  prompt-injection resistance is structural, not empirically tested.
- **POSIX process-group kill was executed through WSL, not native POSIX CI.**
  The Windows `taskkill /T /F` branch is tested natively; a WSL-hosted POSIX
  Python exercises the `killpg` SIGTERM -> SIGKILL escalation. Hosts without
  WSL skip that test with an explicit reason.
- **No encryption or signing.** The SQLite database and artifacts may contain
  source excerpts and patch diffs in plaintext; backups are checksummed but not
  signed or encrypted.
- **Retention is global, not per category.** `artifact_retention_days` and
  `audit_retention_days` exist; scheduled cleanup is not implemented.
- **Alembic is present but unused by the CLI.** Schema migration is the
  additive, idempotent `ensure_schema()` pass. The alembic revisions are
  guarded for that reason, and `alembic upgrade head` over an `ensure_schema`
  database no longer raises; the alembic-built schema now matches the ORM
  metadata exactly, but the CLI still does not run migrations for you.
- **A suite that is silent in *both* runs is now detected.** The judging run
  pins the collection patterns itself, so the set of tests the suite should
  contain is computable statically (an AST inventory of the test files the run
  collects). A file that defines tests but contributes fewer collected ids than
  it defines means the repository's own suite is not collecting its own tests;
  the verdict is `inconclusive` with a named reason that names the file and the
  counts, never `verified`. The candidate must not collect fewer than the
  baseline did. What remains: a test *generated at runtime* is not a statically
  defined test, so the inventory cannot see it.
- **The audit chain is keyed, so a database writer alone cannot forge it.** The
  entry hashes and the anchor are HMAC-SHA256 under a key that lives outside
  the database (`<config dir>/audit-chain.key`, or `AUTOFIX_AUDIT_KEY`); a
  writer with database access but no key can neither forge a link nor the
  anchor, and a missing key is reported as "unverifiable" with a named reason
  rather than as a pass. The limit that remains: a writer on the same OS
  account who can read the key file can still forge the chain -- the key is a
  secret, not a signature.
- **No standalone packaging or SBOM.** Install as a Python package; no signed
  binary, container image pinning, or SBOM generation.
- **`config show` human output loses TOML section headers** because Rich
  interprets `[section]` as markup. Use `--json` for machine-readable output.
- **Legacy web code remains in the tree and is unsupported.**
  `src/autofix_os/api/`, `src/autofix_os/dashboard/`,
  `src/autofix_os/auth/` and `src/autofix_os/main.py` come from an earlier
  product spec. They are typed like everything else and are covered by the
  strict mypy gate, which runs over the whole package with no exclusions; they
  are not advertised or documented. They are not part of the terminal-first
  release.

[Unreleased]: https://github.com/KUNDURUHIMANEESHREDDY/CodeMend/compare/v0.1.0...HEAD

## [0.1.0] - 2026-10-18

Initial Phase 0 foundation. Version string reported by
`autofix version` and declared in `pyproject.toml` is `0.1.0`.

### Added

- Package metadata, `autofix` console entry point, Python 3.11+ requirement.
- CLI skeleton, error taxonomy, exit-code mapping and the `doctor` command.
- The documentation set listed above.

This release is **not** production-ready under spec section 17. Treat the
"Known gaps and limitations" list above as part of the release contract.
