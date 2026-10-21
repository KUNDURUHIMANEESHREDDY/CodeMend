# Security Policy

AutoFix OS analyzes untrusted repositories and, in repair modes, runs tools
against their content. Security is therefore part of the product surface, not
an afterthought. This file is the entry point; the detailed material lives in:

- [`docs/threat-model.md`](docs/threat-model.md) - assets, trust boundaries,
  threats and the current control status of each.
- [`docs/security.md`](docs/security.md) - the concrete mechanisms that exist
  today (redaction, terminal-escape sanitisation, path safety, subprocess
  hardening) and their known gaps.
- [`docs/operations.md`](docs/operations.md) - safe operating practice.

## Supported versions

Security fixes are applied to the current `0.1.0` line only. AutoFix OS is at
Phase 0: it is usable, but it has **not** been validated as production-ready
against the spec definition of production-ready (section 17). See
[`CHANGELOG.md`](CHANGELOG.md) and [`README.md`](README.md#limitations-and-known-gaps)
for the honest capability statement.

## Reporting a vulnerability

**Please do not open a public issue for a security vulnerability.**

Report privately through GitHub's "Report a vulnerability" flow on the
repository's **Security** tab (GitHub Private Vulnerability Reporting), or
email the maintainers listed in the repository metadata. If you cannot reach
either channel, open a minimal public issue that says only "security report
request - need a private channel" and no details.

Include, where possible:

- affected command and version (`autofix version`);
- operating system and Python version;
- a minimal, self-contained reproduction (a repository fixture or exact
  command sequence);
- the impact you believe is reachable, and whether the repository content is
  attacker-controlled in your scenario;
- whether the issue requires the target repository, the operator, or a
  third-party scanner to be malicious.

**Do not include live credentials, tokens, private repository contents, or
personal data in a report.** Redact them first; we can ask for a private
channel if the raw value is essential.

## What to expect

| Stage | Target |
|---|---|
| Acknowledgement | within 5 business days |
| Initial triage and severity assessment | within 10 business days |
| Fix or documented mitigation for high severity | best effort, coordinated with the reporter |

We will credit reporters in the release notes unless you ask us not to.

## In scope

- AutoFix OS CLI code under `src/autofix_os/`.
- Packaging and release process for this repository.
- Command-injection, path-traversal, terminal-escape injection, and secret
  disclosure in AutoFix OS's own output and state.
- Prompt-injection or policy-bypass paths that affect AutoFix OS's own
  decisions.

## Out of scope

- Vulnerabilities in third-party scanners (Ruff, Bandit, Semgrep, Gitleaks,
  OSV-Scanner, Trivy, Checkov, mypy, pyright) - report those upstream. AutoFix
  OS is responsible only for how it invokes and interprets them.
- Vulnerabilities in the target repositories AutoFix OS is asked to scan.
- Findings that require an already-compromised host or operator account.
- The legacy FastAPI web API and HTML dashboard code under
  `src/autofix_os/api/`, `src/autofix_os/dashboard/`, `src/autofix_os/auth/`
  and `src/autofix_os/main.py`. These are out of scope for the terminal-first
  release (spec section 3.2 / 19 item 2). They are **not** documented, not
  supported, and no security guarantee is made for them.

## Security posture summary

What is implemented and tested today:

- Secret redaction for config, logs, artifacts and terminal output, from one
  shared pattern list (`src/autofix_os/config/redaction.py`,
  `src/autofix_os/security/redaction.py`).
- ANSI/control-character stripping before rendering untrusted text
  (`src/autofix_os/telemetry/logging.py`).
- Path-containment safety helpers that reject absolute paths and `..`
  traversal, and refuse protected system/OS/application locations as a
  repository (`src/autofix_os/security/path_safety.py`).
- A positive child-environment allowlist for subprocesses: 27 named variables
  plus forced `NO_PROXY=*` / `NO_COLOR=1`. Unknown names, `PYTHONPATH` and
  credential carriers such as `AWS_PROFILE`, `SSH_AUTH_SOCK`,
  `GIT_SSH_COMMAND`, `KUBECONFIG` and `DOCKER_CONFIG` are dropped
  (`src/autofix_os/security/env.py`, used by
  `src/autofix_os/scanners/broker.py`).
- Subprocess argument arrays (`shell=False`), bounded output, timeouts and
  process-tree termination (`src/autofix_os/scanners/broker.py`).
- One execution seam for repository-controlled commands
  (`src/autofix_os/sandbox/executor.py`): repository tests, `py_compile` and the
  patch-generation `ruff` calls run in a disposable Docker container by default
  (no network, non-root, read-only root, capabilities dropped, limits, mount and
  env validation) or on the host under the explicit trusted-local `process`
  runtime. Every repair path uses it, including the legacy
  `orchestration/repair_executor.py` slice, which no longer runs `pytest` on the
  host directly and now resolves its own configuration when the caller does not
  pass one.
- Fail-closed sandbox preflight: `docker` is accepted only when the CLI
  resolves, the daemon answers and the configured image is present; otherwise
  repair refuses before any side effect and names the missing precondition
  (`src/autofix_os/sandbox/preflight.py`).
- A repair path that works in a disposable Git worktree and never edits the
  user's active working tree.
- No fabricated model output on the deterministic path: `--no-model` resolves to
  `llm.provider = "none"` (`NullLLMProvider`), which refuses to produce output,
  instead of the `FakeLLMProvider` test double. Repairs under it come from
  deterministic fixers only; when none applies the outcome is the named
  non-repair `unresolved` (exit code 5), never a patch built from canned output
  (`src/autofix_os/llm/llm.py`, `src/autofix_os/cli/spec_commands.py`).
- A protected-file invariant: an **always-protected core** - the test tree
  (`tests/**`), `conftest.py`, the CI workflows (`.github/workflows/**`), the
  runner configuration that decides how the verifier executes the suite
  (`pyproject.toml`, `pytest.ini`, `tox.ini`, `setup.cfg`), the
  pytest-shadowing files (`pytest.py`, `pytest/`, `sitecustomize.py`,
  `usercustomize.py`) and the policy files (`SECURITY.md`, `.autofix.toml`,
  `ruff.toml`, `mypy.ini`, `.pre-commit-config.yaml`) - can neither be modified
  nor deleted by a repair patch, and the operator-only switch
  `policy.forbid_protected_path_edits = false` (a repository policy cannot set
  it false) cannot relax it
  (`src/autofix_os/security/path_safety.py:202`,
  `src/autofix_os/patching/diff_policy.py:73`,
  `src/autofix_os/verification/engine.py:411`;
  `tests/unit/test_security_paths.py::test_operator_opt_out_cannot_disable_always_protected_paths`).
  The switch relaxes only the operator's own `policy.protected_paths`, which is
  enforced **in addition to** the core set and normalized to
  repository-relative POSIX globs; an absolute, drive-letter or `..` entry is
  rejected at configuration load instead of being silently dropped
  (`src/autofix_os/config/schema.py:193`). Matching is case-folded on both
  sides, so `SECURITY.md` matches `security.md`
  (`src/autofix_os/security/path_safety.py:303`;
  `tests/unit/test_security_paths.py::test_protected_matching_casefolds_the_patterns_too`).
- Binary changes are rejected by default, and detection reads the changed
  files' **bytes**, not git's rendering: a NUL byte, invalid UTF-8 or a low
  share of printable characters counts as binary, so a high-byte blob behind a
  text extension is caught (`src/autofix_os/security/binary_policy.py:105`,
  `:134`; `src/autofix_os/patching/diff_policy.py:184`;
  `tests/unit/test_binary_policy.py::test_the_diff_policy_rejects_a_text_named_binary_file`).
  `policy.allow_binary_changes = true` only admits extensions listed in
  `policy.allowed_binary_extensions` (`src/autofix_os/patching/diff_policy.py:78`).
- Publication revalidates the **remote** base immediately before pushing: if
  the base branch moved since verification, or the remote base cannot be read,
  the patch is reported stale and publication is refused
  (`src/autofix_os/github/publish.py:551`;
  `tests/unit/test_github_publish_hardening.py::test_a_moved_remote_base_is_stale`,
  `::test_an_unreadable_remote_is_refused`). The remote URL is validated - a
  URL that starts with `-` is refused - and passed after a `--` separator
  (`src/autofix_os/github/publish.py:150`, `:543`, `:565`, `:701`).
- Audit events are hash-chained per repository (`prev_hash` / `entry_hash`,
  HMAC-SHA256 under the chain key over a canonical serialization); `verify_chain`
  reports the first edited or deleted link, and `autofix doctor` includes that
  check (`src/autofix_os/audit/audit.py`, `src/autofix_os/cli/doctor.py`). Each
  event also writes a keyed anchor (event count + head hash) in the same
  transaction, so a deleted tail or a wiped table is reported as not-ok by
  `autofix doctor` (`src/autofix_os/audit/audit.py`;
  `tests/unit/test_audit_anchor.py::test_a_deleted_tail_is_detected`,
  `::test_a_wiped_table_is_detected`).
- The chain key lives outside the database - `<config dir>/audit-chain.key`, or
  the `AUTOFIX_AUDIT_KEY` environment variable for managed deployments - and
  is never written into the database, an audit event, a report or the doctor
  output (`src/autofix_os/audit/chain_key.py`;
  `tests/unit/test_audit_chain_signed.py::test_the_key_never_appears_in_the_doctor_output_or_an_exported_report`).
  It is the operator's to back up and to permission: it is created owner-only
  on POSIX (the configuration directory's ACL on Windows), and a lost key makes
  the chain unverifiable rather than quietly re-keyed.
  A missing key is reported as *unverifiable*, never as a pass, and a rotated
  key still verifies the events written before the rotation.
- Diagnosis and planning prompts fence repository, scanner and model output in
  a nonce-delimited `UNTRUSTED DATA` block, after the trusted policy preamble
  and before the trusted task instructions; such text cannot occupy an
  instruction position (`src/autofix_os/llm/llm.py`).
- Repository policy is an allowlist that can only narrow the operator's
  posture; `scanners.tool_paths`, `policy.mode`, sandbox/LLM/GitHub/storage/
  resource/logging keys cannot be set by a repository
  (`src/autofix_os/config/loader.py`).
- `autofix apply` requires persisted verification evidence - a verified patch
  artifact, a verified attempt and a `repaired` finding - before touching a
  branch.

Known limits (see the linked docs for detail and impact):

- Container execution was proven on the machine this was built on: the image
  was built and a real repository suite ran inside it
  (`tests/integration/test_sandbox_container_real.py`,
  `tests/integration/test_sandbox_prove_real.py`), and `autofix sandbox prove`
  exercises the same preflight and the same executor the repair uses. What that
  proof does not cover: no adversarial escape attempt has been made against the
  container boundary.
- The scanner tools follow the operator's runtime decision like everything
  else: with a container runtime in force they run inside it through the
  context-local seam (`src/autofix_os/sandbox/executor.py:9`;
  `src/autofix_os/scanners/broker.py:206`), and the sandbox image carries the
  scanner tools, so a scanner run in the container is a real run of the
  operator's tools. A tool the image does not carry is reported as
  unavailable, never as a clean result.
- The real LLM provider (`src/autofix_os/llm/openai_compat.py`) is wired into
  diagnosis/planning and exercised over real HTTP against a loopback
  OpenAI-compatible server: the redacted context and the schema instruction in
  the request, the response parsed and schema-validated, the typed errors, the
  consent gate sending no request at all, and no key in the audit metadata
  (`tests/integration/test_llm_provider_live_loopback.py`). No live vendor
  account was used, so vendor-specific behaviour (latency, rate limits,
  billing, retention) and any adversarial injection corpus remain unproven.
- `autofix github publish` performs a real non-force push and `gh pr create`,
  but it was validated against a local bare remote and a fake `gh`, not live
  github.com.
- Redaction is pattern-based and the SQLite database and artifacts are not
  encrypted.
- The audit chain is tamper-evident against a database writer who does **not**
  hold the chain key: the rows are signed with HMAC-SHA256 under a key that
  lives outside the database, and the anchor is keyed as well, so such a
  writer can produce neither a valid chain nor a valid anchor
  (`src/autofix_os/audit/chain_key.py`). The limit is honest: a writer on the
  same OS account who can read the key file can still forge the chain. The key
  is a secret, not a signature - the chain shows that the rows were written by
  somebody who had the key and have not been edited since, not *who* wrote
  them. The anchor does make deleting the latest events, or wiping the table,
  visible to `autofix doctor`. Events written before the chain existed are
  reported as unverifiable.
