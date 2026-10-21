# Threat model

AutoFix OS reads repositories it does not control, runs third-party tools against
them, and (in repair modes) writes patches into disposable Git worktrees and may
push a branch to GitHub. The threat model below follows spec sections 7 and 10.

Scope: the terminal-first CLI. The legacy FastAPI API, dashboard and auth code
are explicitly out of scope.

## Assets

| Asset | Why it matters |
|---|---|
| The operator's active Git working tree and uncommitted changes | Losing or rewriting them is data loss |
| Host credentials: SSH keys, cloud credential stores, `.env` files, `gh` tokens, LLM API key | Exfiltration or misuse |
| The AutoFix local state: SQLite DB, artifacts, worktrees | Contains source excerpts, findings and patch diffs |
| The integrity of AutoFix's own decisions (policy, verification, exit codes) | A manipulated decision silently ships a bad patch |
| The target repository's own secrets | AutoFix must not copy or print them |
| The target GitHub repository | An unauthorized push or PR is a real side effect |
| Third-party scanner and model providers | Availability and cost |

## Trust boundaries

```text
[ operator / trusted config ]  --trusted-->
        |
        v
[ AutoFix CLI process ]  --must not execute untrusted content as instructions-->
        |
        | spawns subprocesses (argument arrays, process groups)
        v
[ scanner / repair / test subprocesses ]  <--untrusted input: repository content-->
        |
        v
[ repository content, scanner output, test output, logs ]  <--UNTRUSTED DATA-->

[ external LLM provider ]  <--receives redacted context only after explicit consent-->
[ GitHub via gh/git ]      <--receives a verified patch after an explicit command-->
```

The central rule from spec section 7.2: **repository content, scanner output,
README text, comments, filenames and issue text are untrusted data, never
policy.** Nothing in a scanned repository may change AutoFix's policy, grant it
tools, or authorize a side effect.

## Threats and current control status

Legend: **Controlled** = implemented and tested. **Partial** = implemented but
incomplete, best-effort, or not exercised against a live adversary. **Gap** =
not implemented; do not rely on it.

| # | Threat | Status | Mechanism / gap |
|---|---|---|---|
| T1 | Malicious repository content executes on the host during scan | **Partial** | Scanners follow the operator's runtime decision: with a container runtime in force they run inside it through the context-local seam (`scanners/broker.py:206`; `sandbox/executor.py:9`), and the image carries the scanner tools, so a scanner run in the container is a real run of them. Under the trusted-local `process` runtime, or when the container cannot be honoured, the scanner tools run on the host and the scan says so; the repair path refuses instead (`sandbox/preflight.py:64`). A scanner that executes repository content (a build step) runs wherever the operator's runtime puts it - there is no namespace isolation of its own. |
| T2 | Prompt injection through source comments, README, filenames or scanner output | **Partial** | Repository, scanner and model text is fenced in a nonce-delimited `UNTRUSTED DATA` block, placed after the trusted policy preamble and before the trusted task instructions (`llm.build_agent_prompt`, used by the diagnosis and planning engines); output is schema-validated; policy is deterministic. A real OpenAI-compatible provider exists and is exercised over real HTTP against a loopback OpenAI-compatible server (`tests/integration/test_llm_provider_live_loopback.py`); there is still no adversarial injection corpus. |
| T3 | Model or tool output is treated as policy | **Partial** | Policy, eligibility and exit codes are computed in deterministic code, never by the model. The model returns a structured `DiagnosisReport`/`RepairPlan.` Structurally enforced; not adversarially tested. |
| T4 | Command injection via a scanner argument or path | **Partial** | Subprocesses use argument lists; adapter flags are static; paths are list elements, not shell strings. `safe_relative_path` rejects absolute paths and `..`. No central executable allowlist; the operator-only `scanners.tool_paths` can point at any binary. |
| T5 | Path traversal / symlink escape in patch tools | **Controlled** | `safe_relative_path` rejects absolute paths and `..`, resolves symlinks, and verifies containment. Covered by `tests/unit/test_patching_tools.py`. |
| T6 | Terminal escape / control-character injection | **Controlled** | `sanitize_terminal_string` strips ANSI escapes and control characters; applied to finding titles, tool versions, GitHub output, logs and diffs. |
| T7 | Secret leakage into logs, config output or artifacts | **Partial** | Redaction covers known token formats and sensitive key names; `config show`, logs, LLM context and GitHub output are redacted. Patterns are format-based; artifacts and the DB are unencrypted. |
| T8 | Secret values printed from secret-scanner findings | **Partial** | Findings carry rule IDs, paths and line numbers; adapters do not copy the matched value. The Phase 2 test asserts the fake AWS key never appears in stored evidence. No exhaustive test over every output path. |
| T9 | Reading host credentials or unrelated files | **Partial** | Context gathering reads the finding's file under the repository root; patch tools are scoped to the worktree; children get a positive environment allowlist, so credential-carrier variables are not inherited; `validate_repo_path` refuses protected system/OS/application locations as a repository. There is no OS-level file sandbox around the CLI process. |
| T10 | Host credentials passed into a subprocess | **Partial** | Children get a positive allowlist of 27 names plus forced `NO_PROXY=*`/`NO_COLOR=1` (`security/env.py`); `PYTHONPATH`, `AWS_PROFILE`, `SSH_AUTH_SOCK`, `GIT_SSH_COMMAND`, `KUBECONFIG` and `DOCKER_CONFIG` are dropped. Credential *files* on disk are still reachable by a child that knows a path outside the allowlist. |
| T11 | Modification of the user's active working tree | **Controlled** | Repair runs in a disposable worktree at the base SHA; `apply` uses a temporary worktree and refuses existing branches or a dirty tree. Tests assert byte-for-byte immutability. |
| T12 | Overwriting a user branch or the default branch | **Partial** | `apply` refuses to reuse an existing branch; `github publish` refuses the default branch, revalidates the remote base and never force-pushes. Worktree creation reclaims only an `autofix/*` branch at the same base that is not checked out, and fails closed otherwise. |
| T13 | Pulling/creating a PR the operator did not authorize | **Partial** | Publication runs only on an explicit `github publish`, requires a `verified` attempt and a checked patch, revalidates the remote base with `git ls-remote` (a moved or unreadable base refuses publication), validates the remote URL (one starting with `-` is refused) and passes it after a `--` separator (`github/publish.py:150`, `:543`, `:565`, `:701`), uses a dedicated `autofix/...` branch and a draft PR, and honours `allowed_repositories`. The push is proven over a real transport against a local bare remote - the branch really lands, the push is not forced, the default branch is refused and a moved base is refused as stale (`tests/integration/test_github_publish_local_push.py`); only the `gh` CLI boundary is stubbed, so the GitHub API and the PR step remain unproven. |
| T14 | Container/sandbox escape | **Partial** | Repository tests, `py_compile` and patch tools run in a disposable container with `--network none`, non-root user, read-only root, dropped capabilities, `no-new-privileges`, resource limits, component-wise mount validation and a scrubbed env, behind a fail-closed preflight. The path was proven on the machine this was built on: the image was built and a real repository suite ran inside it (`tests/integration/test_sandbox_container_real.py`, `tests/integration/test_sandbox_prove_real.py`), and `autofix sandbox prove` exercises the same preflight and executor the repair uses. The boundary is also ATTACKED: `tests/integration/test_sandbox_escape_attempts.py` runs seventeen real escape attempts against the real container - reading a host file outside the mount, reaching the runtime socket, running as root, writing into the image filesystem, reaching the network, reading the operator's environment, escaping to the host, exceeding the memory limit and leaving a container behind, then the vectors the first wave did not name: a symlink in the repository pointing at a host path, `/proc` and `/sys`, `mknod`, a write through the read-write mount, the bounded scratch areas, the bounded lifetime and the environment beyond the allowlist. Every one of them was refused. The honest remainder: a container boundary is not a proof of safety. The suite is a regression guard over the vectors it names, not a guarantee that no other vector exists, and the memory limit was observed to bite only on a clear overrun on this host. |
| T15 | Resource exhaustion / runaway subprocess | **Partial** | Every subprocess gets a timeout, output cap and process-tree kill; diff policy bounds files and lines. Declared memory/CPU/PID limits apply to container runs; host subprocesses get no rlimits. |
| T16 | Denial of service through a huge repository | **Partial** | `max_files_inspected`, `max_repository_size_mb`, `total_findings_cap` and output caps exist. Enforcement points are inconsistent; not hard guarantees. |
| T17 | Malicious model output (patch that deletes files or exfiltrates) | **Partial** | Output is schema-validated; patches must pass diff policy, protected-path and binary-change policy (binary changes are judged from the changed files' bytes, `security/binary_policy.py:105`), patch-integrity, workspace, syntax, test, rescan and new-findings checks before `verified`. The always-protected core cannot be relaxed by `policy.forbid_protected_path_edits = false` (`patching/diff_policy.py:73`). Only a mocked model has been exercised. |
| T18 | Tampering with AutoFix's stored state | **Partial** | Audit events are hash-chained per repository (`audit_events.prev_hash`/`entry_hash`) and signed with HMAC-SHA256 under a chain key that lives *outside* the database (`<config dir>/audit-chain.key`, or the `AUTOFIX_AUDIT_KEY` environment variable); `verify_chain` reports the first edited or deleted link and `autofix doctor` runs it. Each event also writes a *keyed* anchor (event count + head hash) in the same transaction, so truncating the newest events or wiping the table is reported as not-ok (`audit/audit.py`; `audit/chain_key.py`; `cli/doctor.py`; `tests/unit/test_audit_anchor.py::test_a_deleted_tail_is_detected`; `tests/unit/test_audit_chain_signed.py`). A missing key is reported as *unverifiable*, never as a pass; a rotated key still verifies the events written before the rotation; and the key never appears in the database, an audit event, a report or the doctor output. The limit stays honest: the chain is tamper-evident against a database writer who does **not** hold the key. A writer on the same OS account who can read the key file can still forge the chain and the anchor alike - the key is a secret, not a signature, so the chain shows that the rows were written by somebody who had the key and have not been edited since, not *who* wrote them. SQLite and artifacts are still plain files with user permissions. |
| T19 | Supply-chain compromise of a scanner/tool | **Gap** | Tools are invoked from `PATH`; no pinned images in use, no signature verification at runtime. CI has a separate advisory dependency audit for AutoFix's dependencies. |
| T20 | Data egress to an external provider without consent | **Partial** | A real OpenAI-compatible provider exists but refuses to construct or call unless `data_sharing_consent=true` plus a key and endpoint; context is path-filtered and redacted; no silent fallback to mock. Live vendor retention and regional processing are unproven. |
| T21 | Duplicate or replayed GitHub publication | **Partial** | A durable idempotency key plus remote branch/PR lookup prevents a second PR for the same attempt. Tested with a fake `gh`; a partial remote failure could still leave a branch without a PR. |

## Assumptions

- The operator's machine and Python installation are not already compromised.
- The operator's config file and environment are trusted; a repository policy
  file is **not** trusted and is sanitized before merge. Only three `[policy]`
  keys survive `sanitize_repo_policy`: categories (intersected with the
  operator's), `require_regression_test` and `forbid_protected_path_edits`
  (both tighten-only). Everything else is dropped.
- Third-party scanner binaries are semi-trusted: bounded inputs, but host
  execution.
- `gh` is authenticated by the operator; AutoFix never stores its token.

## Known gaps you must not paper over

1. **No isolation of untrusted execution under the trusted-local runtime.** The
   scanner tools follow the operator's runtime decision like everything else
   (`sandbox/executor.py:9`; `scanners/broker.py:206`): with a container
   runtime in force they run inside it, and under the explicit `process`
   runtime they run on the host with the allowlisted environment and the scan
   says so. Repair and verification route their repository-controlled commands
   through the executor seam either way.
2. **The container boundary is attacked, but it is not a proof of safety.** The
   container path was proven on the machine this was built on - the image was
   built and a real repository suite ran inside it
   (`tests/integration/test_sandbox_container_real.py`,
   `tests/integration/test_sandbox_prove_real.py`) - and seventeen real escape
   attempts against the real container were refused
   (`tests/integration/test_sandbox_escape_attempts.py`: the host filesystem
   outside the mount, the runtime socket, root, the image filesystem, the
   network, the operator's environment, escape to the host, the memory limit,
   leftover containers, a symlink in the repository, `/proc` and `/sys`,
   `mknod`, a write through the read-write mount, the bounded scratch areas,
   the bounded lifetime and the environment beyond the allowlist). That is a
   regression guard over the vectors it names, not a guarantee that no other
   vector exists - a malicious image, a kernel-level escape and a compromised
   daemon are outside what any suite of this shape can show. One measured
   caveat from the same run: the memory limit bit only on a clear overrun (a
   1.4x overrun was not killed), so the limit is configured and visible in
   the container's cgroup but only approximately enforced by Docker Desktop
   for Windows. The CPU quota, by contrast, reaches the container and is
   enforced (18.2s of CPU work against a 1-CPU quota, 12.6s against 2).
3. **Verification is strong but not adversarial.** It checks patch integrity,
   base freshness, apply, diff policy, workspace, syntax, tests, origin rescan,
   secret rescan and new high/critical findings. It does not prove semantic
   correctness, and a repository with no tests can still verify on the other
   checks (the test check is recorded as `not_applicable`, never as a pass).
4. **Publication is real but not live-tested.** The gates, the non-force push
   and the draft PR are implemented, and the push is proven over a real
   transport against a local bare remote
   (`tests/integration/test_github_publish_local_push.py`); only the `gh` CLI
   boundary is stubbed, so no real GitHub repository or PR was created.
5. **No integrity or at-rest protection for local state.** Artifacts may contain
   source excerpts and patches; the DB and artifacts are unencrypted.
6. **The resolution container's network is unrestricted.** Docker's bridge
   network has no per-host restriction, and that was measured on this host:
   the resolution container reached pypi.org, example.com and a raw IP
   (1.1.1.1:443). What bounds it is not the network but the command: the only
   thing it ever runs is the pip invocation AutoFix OS builds (our own parsed
   pins, the operator's index, `--only-binary=:all:`, so nothing is ever
   built), it carries no credentials, sees no host filesystem, has a read-only
   root, runs non-root with dropped capabilities, and is disposable. The one
   posture with no egress at all is `sandbox.network = "disabled"`, where the
   prefetch refuses instead of resolving without one. An operator who needs the
   egress restricted to one host must enforce it outside the container: a
   private index they control, or a firewall on the host that runs the
   resolution.
7. **The LLM provider has no adversarial eval.** Prompt injection and malicious
   model output are mitigated structurally, not empirically.
