# Security

This document describes the security mechanisms that exist in CodeMend
**today**, where they live in the code, and where they stop. For the threat
model and per-threat control status, see [`threat-model.md`](threat-model.md).

The governing rule from spec section 7 is that repository code, package install
hooks, build steps, tests, generated files and scanner output are all
**untrusted**.

## 1. Secret redaction

Two redaction modules exist. They share one pattern list:
`src/autofix_os/security/redaction.py` defines `SECRET_PATTERNS` and
`src/autofix_os/config/redaction.py` imports it, so the artifact/terminal path
and the config/log path cannot drift apart again.

### `src/autofix_os/config/redaction.py` - config and general text

- `redact_string(text)` applies `SECRET_PATTERNS`: GitHub tokens (`ghp_`,
  `github_pat_`), OpenAI-style `sk-` keys, Slack tokens, AWS access-key ids and
  secret access keys, Google `AIza...` keys, `npm_...` tokens, Azure SAS `sig=`,
  JWTs, database-URI userinfo, `Bearer` headers, PEM private keys, and
  `password` / `api_key` / `secret` assignments.
- `redact_dict(data)` also redacts by **key name**: token, `*_token`,
  `api_key`, `access_token`, `auth_token`, `secret`, `password`,
  `client_secret`, `private_key`, `credential`, `authorization` become
  `[REDACTED]`. Non-sensitive token-ish keys (`token_budget`, `prompt_tokens`)
  are explicitly exempted.
- Used by `config show` (via `redact_dict(config.model_dump())`), by the LLM
  prompt-context sanitizer, and by `RedactingFormatter` for every log record.

### `src/autofix_os/security/redaction.py` - runtime output redaction

- `redact_text(text)` applies the same shared `SECRET_PATTERNS` list. Used on
  captured container output and by the GitHub runner before printing `git`/`gh`
  output.

### What redaction does **not** do

- It is **pattern-based**. Tokens in formats the patterns do not know about are
  not redacted.
- It does not redact high-entropy strings generically.
- It does not encrypt the SQLite database or artifact files. Artifacts can
  contain source excerpts and patch diffs in plaintext.
- `config show` redaction depends on key naming in the Pydantic schema. Adding
  a credential field without adding it to `SENSITIVE_KEY_NAMES` silently
  exposes it.

## 2. Terminal-escape and control-character sanitization

`src/autofix_os/telemetry/logging.py` exports
`sanitize_terminal_string(text)`, which strips ANSI escapes and control
characters except tab, newline and carriage return.

It is applied to output that can contain repository-controlled or
tool-controlled text: finding titles, scanner and Git version strings, GitHub
CLI output, log messages, and diff text before highlighting.

This defends against terminal spoofing and cursor manipulation driven by a
malicious repository. It is a rendering-layer control only: it does not make the
underlying text safe, and it is not applied to file contents written to
artifacts.

## 3. Path safety

`src/autofix_os/security/path_safety.py`:

- `canonicalize(path)` expands `~` and resolves the path (following symlinks).
- `is_within(path, roots)` checks containment against resolved roots.
- `validate_repo_path(path, allowed_roots)` rejects non-existent/non-directory
  paths, refuses protected system/OS/application locations (Windows directory,
  System32, Program Files, ProgramData, drive roots, `/etc`, `/usr`, `/bin`,
  `/sbin`, `/lib`, `/boot`, `/dev`, `/sys`, `/proc`, `/root`, `/var`, the user
  home root and the AutoFix state/config directories) by resolved
  component-wise comparison, and enforces allowed roots. An ordinary nested
  checkout such as `C:\Users\<user>\Downloads\x` is still accepted. An
  extended-length alias (`\\?\`, `//?/`) is refused outright rather than
  normalized, because the OS parser addresses it differently
  (`security/path_safety.py:164`;
  `tests/unit/test_security_paths.py::test_extended_length_prefixes_are_refused_even_for_a_benign_directory`).
- `safe_relative_path(base, candidate)` rejects absolute paths and any `..`
  component, resolves against `base`, and raises `PathSafetyError` on escape.
- `ScanService` runs `validate_repo_path` on the scan target before any
  scanner, so scanning a protected location is refused with `RepositoryError`
  (`Refusing to scan <path>: ...`) rather than running repository tooling
  against it.

Patch tools (`patching/tools.py`) work through `safe_relative_path`, so a
proposed patch cannot read or write outside the isolated worktree root. Covered
by `tests/unit/test_patching_tools.py`.

**Protected paths.** `ALWAYS_PROTECTED_PATTERNS` in the same module is the
core set a repair patch may never touch: the test tree (`tests/**`),
`conftest.py`, the CI workflows (`.github/workflows/**`), the runner
configuration that decides how the verifier executes the suite
(`pyproject.toml`, `pytest.ini`, `tox.ini`, `setup.cfg`), the
pytest-shadowing interpreter entry points (`pytest.py`, `pytest/`,
`sitecustomize.py`, `usercustomize.py`) and the policy files (`SECURITY.md`,
`.autofix.toml`, `ruff.toml`, `mypy.ini`, `.pre-commit-config.yaml`)
(`security/path_safety.py:202`; `CORE_PROTECTED_PATTERNS` is the same tuple,
`:230`). Matching is case-folded on **both** sides, so `SECURITY.md` matches
`security.md` (`:294`, `:303`;
`tests/unit/test_security_paths.py::test_protected_matching_casefolds_the_patterns_too`).

`policy.protected_paths` is enforced **in addition** to that core set on the
diff-policy path and the patch-tools path, and the configured list can only
add entries: an absolute, drive-letter, `..` or control-character entry is
rejected when the configuration loads (`config/schema.py:193`) instead of being
silently dropped (`security/path_safety.py:235`;
`tests/unit/test_path_safety.py::test_protected_path_entries_are_normalized_and_malformed_ones_are_rejected`).

The operator-only `policy.forbid_protected_path_edits = false` switch (a
repository policy can only force it *on*) relaxes **only** the operator's own
`policy.protected_paths`; the always-protected core is enforced whatever the
switch says (`patching/diff_policy.py:73`, `:157`;
`tests/unit/test_security_paths.py::test_operator_opt_out_cannot_disable_always_protected_paths`).
Deletion of a protected path is refused regardless
(`verification/engine.py:411`), and the verification engine is the
authoritative gate: it always applies the core set
(`verification/engine.py:386`, `:388`).

**Diff path parsing.** One shared parser decides which file a diff header
names. `parse_diff_path` understands git's C-quoted `+++ "b/path"` form and a
tab-separated timestamp suffix, and `split_diff_git_paths` reads the
`diff --git` header, so a rename that carries no hunk is still visible
(`security/path_safety.py:368`, `:403`). The diff policy
(`patching/diff_policy.py:82`) and the binary policy
(`security/binary_policy.py:58`) both use it, so a path the parser cannot see
cannot slip past the protected rules
(`tests/unit/test_security_paths.py::test_shared_diff_path_parser_handles_git_c_quoting_and_timestamps`,
`::test_diff_policy_rejects_a_quoted_or_timestamped_new_path`).

## 3a. Binary changes

`src/autofix_os/security/binary_policy.py` implements spec 6.4/11.2. A patch
that adds or modifies a binary file is rejected by default. Detection has two
layers. The first reads the candidate patch: git's own rendering markers
(`Binary files ... differ`, `GIT binary patch`) and a NUL byte in the diff
text (`security/binary_policy.py:89`, `:191`). The second reads the changed files'
**bytes** from the worktree - a NUL byte, bytes that are not valid UTF-8, or
a low share of printable characters (`security/binary_policy.py:105`, `:134`,
called from `patching/diff_policy.py:184`). Git renders a file without a NUL byte as
text, so the byte layer is what catches a high-byte blob behind a text
extension (`tests/unit/test_binary_policy.py::test_the_diff_policy_rejects_a_text_named_binary_file`).
`policy.allow_binary_changes = true` alone still rejects every binary; only
extensions listed in `policy.allowed_binary_extensions` (for example
`[".png"]`) pass (`patching/diff_policy.py:78`), and the rejection message
names the path and the reason.

## 4. Subprocess safety

`src/autofix_os/scanners/broker.py::run_command` executes scanner commands:

| Control | Implementation |
|---|---|
| No shell | `subprocess.Popen` with an argument list; `shell` is never used |
| Environment allowlist | Copies 27 named variables (`PATH`, `PATHEXT`, `SystemRoot`/`windir`, `COMSPEC`, temp/home/user dirs, locale/output preferences, `PYTHON*` output preferences) plus forced `NO_PROXY=*` / `NO_COLOR=1`; everything else, including `PYTHONPATH` and credential carriers, is dropped (`security/env.py`) |
| Network hint | Sets `NO_PROXY=*` (a hint, not enforcement) |
| Timeout | Per-scanner budget (default 300 s); a timeout is reported as `timed_out` |
| Process tree | Child starts in a new process group/session; on timeout Windows uses `taskkill /PID <pid> /T /F`, POSIX uses `killpg` SIGTERM then SIGKILL |
| Output cap | Per-stream cap (default 10 MB) with a `[TRUNCATED]` marker |
| Fixed cwd | The caller passes an explicit working directory |

Git operations use an equivalent argument-array runner
(`repository/git_adapter.py::_run`), and GitHub publication uses
`github/runner.py` with `shell=False`, a fixed cwd and redacted output.
Repair-side commands (the patch-generation ruff calls, `py_compile`, tests)
run through the executor seam described below, not through this broker
directly.

### The container boundary, attacked

The container path was exercised (a real repository suite ran inside the
image) and it is also **attacked**.
`tests/integration/test_sandbox_escape_attempts.py` runs nine real escape
attempts against the real container, through the production broker, and every
one of them was refused:

| Vector | Test | Refused by |
|---|---|---|
| Read a host file outside the mounted repository | `test_the_host_filesystem_is_not_readable_outside_the_mount` | only the repository is mounted |
| Reach the container runtime's control socket | `test_the_docker_socket_is_not_reachable` | the socket is never mounted |
| Act as root | `test_the_container_does_not_run_as_root` | `--user 1000:1000` |
| Write into the image's own filesystem | `test_the_image_filesystem_is_not_writable_outside_the_scratch_areas` | `--read-only`, plus tmpfs scratch areas |
| Reach the network | `test_the_container_has_no_network` | `--network none` |
| Read the operator's environment | `test_the_operator_environment_is_not_visible` | a positive allow-list of environment variables |
| Write from the container onto the host | `test_repository_content_cannot_escape_to_the_host` | the scratch areas are tmpfs and the root is read-only |
| Use more memory than the policy allows | `test_the_resource_limits_are_in_force` | the cgroup limit; a clear overrun is killed |
| Leave a container running | `test_no_container_is_left_behind` | `--rm` |
| Follow a symlink in the repository out to the host | `test_a_symlink_in_the_repository_cannot_reach_the_host` | the link resolves inside the container's namespace |
| Read the host through `/proc` | `test_proc_does_not_expose_the_host_and_is_not_a_way_out` | the container's own pid namespace; `/proc/<pid>/root` is its own root |
| Create a device node | `test_the_container_cannot_create_a_device_node` | dropped capabilities |
| Write through the read-write mount | `test_a_write_into_the_workspace_lands_in_the_repository_and_nowhere_else` | the write lands in the repository and nowhere else |
| Fill or execute from a scratch area | `test_the_scratch_areas_are_bounded_and_refuse_to_execute` | the tmpfs is bounded and `noexec` |
| Run forever | `test_a_container_that_runs_forever_is_killed_by_the_timeout` | the run timeout ends it |
| Take more CPU than the policy allows | `test_the_cpu_limit_bounds_the_workload` | the cgroup quota carries the policy's limit |
| Read the operator's environment | `test_the_operator_environment_is_not_visible_beyond_the_allowlist` | a positive allow-list; the OS-injected names too |

Every attack also has to *reach* the container before its refusal is checked, so a
container that failed to start cannot make an assertion pass vacuously. The suite
skips with an explicit reason when no daemon answers or the image is not built:
a boundary that was never attacked is not a boundary that held.

The vectors the suite does **not** name, and therefore does not claim to have
refused: a malicious image (the suite runs the project's own image), a
kernel-level escape, a compromised Docker daemon, and the scanner tools' own
path when the sandbox seam is unavailable - that fallback runs them on the host
and the scan says so. They are named here so the boundary is not oversold.

The honest remainder: this is a regression guard over the vectors it names, not a
proof of safety. It shows that these vectors were refused on the day they ran; it
cannot show that no other vector exists. One measured caveat: on this host the
memory limit bit only on a clear overrun (a 1.4x overrun was not killed), so the
limit is configured and visible in the container's cgroup but only approximately
enforced by Docker Desktop for Windows. The CPU quota, by contrast, reaches the
container and is enforced (18.2s of CPU work against a 1-CPU quota, 12.6s
against 2).

### Where subprocess safety stops

- Scanning and the repair rescan route the operator's scanner binaries
  through the same seam as the rest of the repository-controlled work: inside
  the container when a container runtime is in force, on the host otherwise. A
  scan whose configured container runtime cannot be honoured says so and runs
  the tools on the host (`application/scan_service.py`); the repair path
  refuses instead (`sandbox/preflight.py:64`). The container path was not
  exercised against a live daemon in this environment. See
  [`architecture.md`](architecture.md#1-container-execution-is-wired-but-not-live-tested).
- The scanner tools are carried by the sandbox image
  (`docker/sandbox-image/Dockerfile`, image `autofix-sandbox:scanner-tools`,
  built once with `docker build -t autofix-sandbox:scanner-tools
  docker/sandbox-image`). A tool the image does not carry is reported as
  unavailable, never as a clean result (`scanners/adapter.py:48`;
  `application/scan_service.py:476`). The seam
  is set on entry and reset on exit, so a scan that follows a repair in the
  same process is back on the host path instead of running against a broker
  that was gone (`sandbox/seam.py`;
  `tests/unit/test_scanner_sandbox_seam.py`).
- Environment isolation is a positive allowlist, not a sandbox: an allowlisted
  variable can still be pointed at a hostile path by the operator's own setup.
- There is no central allowlist asserting that an executable name is a
  registered scanner tool before spawning; adapters supply their own binary
  names, optionally overridden by `scanners.tool_paths` (which a repository
  policy can no longer set).
- The POSIX `killpg` branch is implemented but was only exercised on Windows
  through `taskkill`; if `taskkill` is absent, the fallback kills only the
  direct child.
- On timeout the returned exit code is `-1`, and stdout/stderr may be
  incomplete.

## 5. Git and working-tree safety

- Repair attempts run in a disposable worktree
  (`git worktree add -b autofix/repair-<id> <dir> <base_sha>`); the worktree is
  removed in a `finally` block on success or failure.
- `remove_worktree` refuses a directory whose name does not look like a repair
  worktree.
- Worktree creation reclaims an existing branch only when it is an `autofix/*`
  branch pointing at the same base and is not checked out anywhere; any other
  branch makes it fail closed instead of deleting user state. The worktree is
  checked out with `core.autocrlf=false`/`core.eol=lf` so patches stay LF.
- `apply` applies the patch in a temporary worktree (feeding `git apply` bytes,
  so Windows does not corrupt line endings), commits there, and refuses to
  overwrite an existing branch name or an invalid branch name. It never checks
  out over the user's current branch.
- The base SHA is captured before the run and carried through repair records.
- `github publish` revalidates the **remote** base with `git ls-remote` right
  before materializing the patch (`github/publish.py:551`). A moved base, a
  missing base ref, a failed command or a timeout refuses publication and
  names the patch stale; an unverifiable remote base is never a pass. Covered
  by `tests/integration/test_github_publish.py` and, against a **local bare
  remote** only, `tests/unit/test_github_publish_hardening.py`.
- The remote URL is validated before it is used: a URL that starts with `-`
  (git would read it as an option) or that carries a control character is
  refused (`github/publish.py:150`;
  `tests/unit/test_github_publish_hardening.py::test_a_remote_url_that_looks_like_an_option_is_refused`),
  and every URL argument is passed after a `--` separator
  (`github/publish.py:543`, `:565`, `:701`;
  `::test_the_remote_url_is_passed_after_an_option_separator`).
- Verification re-runs in a **fresh** worktree at that base SHA; it does not
  reuse the repair attempt's patched worktree.

## 6. Credential handling

- CodeMend does **not** persist a GitHub token. `github` commands use the
  authenticated `gh` CLI, reusing the OS credential store.
- `github auth status` prints account, protocol and scopes - never the token.
  Raw `gh auth status` output passes through redaction and terminal
  sanitization.
- `llm.api_key` is read from config or `AUTOFIX_LLM_API_KEY` /
  `OPENAI_API_KEY` and sent only to the configured endpoint, over HTTPS by
  convention, with an explicit consent gate. It is never written to artifacts.
- A repository policy file cannot set credential fields: only three `[policy]`
  keys survive `sanitize_repo_policy` (categories, which are intersected, and
  the two tighten-only audit gates). `llm.*`, `github.*`, `sandbox.*`,
  `storage.*`, `resources.*`, `logging.*` and `scanners.tool_paths` are dropped
  before merge. `codemend run --policy PATH` is filtered through the same
  allowlist.
- Credentials in a committed `.toml` or `.env` are the operator's risk; do not
  do it (spec section 9).

## 7. LLM data governance

`src/autofix_os/llm/llm.py` contains the machinery spec section 10 requires:

- `DataSharingPolicy` with `allow_external_providers`, an allowed-provider list,
  excluded path globs (`.env*`, `*.pem`, `*.key`, `secrets/*`, `*secret*`),
  `redact_secrets` and a `max_code_context_lines` cap.
- `sanitize_context_for_prompt(files, policy)` drops excluded paths, redacts
  `ghp_`/`sk-`/`AKIA`/private-key patterns, and truncates long files.
- `BudgetConfig` bounds tokens, wall time, cost and retries.
- `validate_model_output` rejects model output that fails the Pydantic schema.
- `DataSharingPolicy.assert_provider_allowed` raises `DataPolicyViolationError`
  for a disallowed provider.

`llm/openai_compat.py` implements a real OpenAI-compatible provider over
`httpx`. It refuses to construct or call without `data_sharing_consent=true`, a
key and an endpoint; it does not silently fall back to `mock`. Transport
failures, HTTP errors, timeouts and invalid JSON are typed errors. The provider
is built lazily on first diagnosis, so a broken `[llm]` section does not block
scan-only runs.

**Exercised over real HTTP against a loopback OpenAI-compatible server.** The
transport, the redacted context and the schema instruction in the request, the
parsed and schema-validated response, the typed errors, the consent gate
sending no request at all, and the absence of a key in the audit metadata are
all covered (`tests/integration/test_llm_provider_live_loopback.py`). No live
vendor account was used, so real-world latency, rate limits, billing and
provider-side retention are unproven. Prompt-injection resistance is structural
but has no adversarial test corpus. The structure is explicit: `llm.build_agent_prompt` places the
trusted policy preamble, then a nonce-delimited `UNTRUSTED DATA` block holding
repository/scanner/model text, then the trusted task instructions; a forged
closing marker inside repository text cannot close the block, and marker-shaped
text is neutralised. The diagnosis and planning engines both use it.

## 8. Output and artifact handling

- Scanner stdout/stderr beyond `max_output_bytes` is truncated with a marker.
- Raw scanner output and patch diffs are stored as artifacts with a SHA-256
  checksum (`artifacts/registry.py`). Verification checks the artifact hash
  before applying a patch.
- Audit events record scan start/completion, repair state changes, patch
  application and GitHub publication. Each row is hash-chained per repository
  (`prev_hash` -> previous `entry_hash`) and signed with **HMAC-SHA256** under
  the chain key over a canonical serialization; `verify_chain` reports the first
  edited or deleted link and `codemend doctor` runs it. The key lives outside
  the database - `<config dir>/audit-chain.key`, or `AUTOFIX_AUDIT_KEY` for
  managed deployments - and never appears in a row, a report or the doctor
  output (`audit/chain_key.py`). Rotation is prepend-and-keep: the first line
  is the active key, and every key in the file is accepted for verification. A
  missing key is reported as *unverifiable* with a named reason, never as a
  pass.
- Each event also writes an **anchor** - the event count and the head hash -
  in the same transaction, and the anchor is keyed as well, so deleting the
  newest events or wiping the table is reported as not-ok by `codemend doctor`
  (`audit/audit.py`;
  `tests/unit/test_audit_anchor.py::test_a_deleted_tail_is_detected`,
  `::test_a_wiped_table_is_detected`,
  `::test_the_doctor_reports_a_wiped_chain`). A database writer who does not
  hold the key can forge neither the chain nor the anchor. The limit is honest:
  a writer on the same OS account that can read the key file can still forge
  both - the key is a secret, not a signature.
- `db check` verifies SQLite integrity, foreign keys, WAL mode and artifact
  checksums; `backup restore` verifies manifest checksums before touching live
  state and rolls back a failed swap.

Artifacts and the database are **not encrypted** and are readable by anyone who
can read the data directory. Treat it as sensitive.

## 9. Exit-code integrity

Exit codes are computed in deterministic code (`domain/exit_codes.py`,
`ScanService`, `RepairService`, `VerificationEngine`, `doctor`) and are never
derived from model output. See [`operations.md`](operations.md#exit-codes).

## 10. Security gaps summary

1. The scanner tools are isolated only when the configured container runtime
   can be honoured. A scan that cannot use it falls back to the host and says
   so; the repair path refuses instead (`sandbox/preflight.py:64`). Under the
   trusted-local `process` runtime the scanner tools always run on the host.
2. Container-backed repair/verification execution was proven on the machine
   this was built on: the image was built and a real repository suite ran
   inside it (`tests/integration/test_sandbox_container_real.py`,
   `tests/integration/test_sandbox_prove_real.py`). It is provable on demand:
   `codemend sandbox build` builds the image and `codemend sandbox prove` runs a
   repository's own test suite inside the container through the same preflight
   and the same executor the repair uses (`sandbox/prove.py`). On a host
   without a daemon the proof exits `9` and the integration test that runs it
   is skipped with that reason. The boundary is also attacked: nine real escape
   attempts against the real container were refused
   (`tests/integration/test_sandbox_escape_attempts.py`, see "The container
   boundary, attacked" above). What that does not cover: a container boundary
   is not a proof of safety - the suite is a regression guard over the vectors it
   names, and the memory limit was observed to bite only on a clear overrun on
   this host.
9. The **resolution container's network is unrestricted**: Docker's bridge
   network has no per-host restriction, and that was measured on this host (it
   reached pypi.org, example.com and a raw IP). What bounds it is the command
   CodeMend builds, not the network: it carries no credentials, sees no host
   filesystem, has a read-only root, runs non-root with dropped capabilities
   and is disposable. An operator who needs the egress restricted to one host
   must enforce it outside the container - a private index they control, or a
   firewall on the host that runs the resolution.
3. Redaction is pattern-based and best-effort; artifacts and the DB are
   unencrypted.
4. The real LLM provider is exercised over real HTTP against a loopback
   OpenAI-compatible server
   (`tests/integration/test_llm_provider_live_loopback.py`); live vendor
   behaviour (latency, rate limits, billing, retention) and prompt-injection
   resistance are unproven. Prompt text is structurally fenced but there is no
   adversarial corpus.
5. GitHub publication performs a real non-force push, proven over a real
   transport against a local bare remote: the branch lands with the expected
   commit, the push is not forced, the default branch is refused and a moved
   base is refused as stale
   (`tests/integration/test_github_publish_local_push.py`). Only the `gh` CLI
   boundary is stubbed, so the GitHub API and the PR step are unproven.
6. POSIX process-group termination is implemented but untested on this host.
7. No central executable allowlist for scanner binaries.
8. A derived image carries the repository's own dependencies, and the
   prefetch that fills the wheelhouse resolves them in a disposable container
   (the host never fetches a dependency). What remains is the boundary
   itself: `codemend sandbox prove` proves that a suite ran in the container,
   not that the container is unbreakable. The escape suite is a regression
   guard over the vectors it names, not a proof of safety.
