# P0.2 security-boundary audit (2026-12-05)

Scope: host process creation, Docker isolation, secrets/tokens, filesystem and
state. Four independent read-only audits were run in parallel, then every
reported issue was checked against the code before action. Local scanners:
`bandit` (5 medium, 63 low), `detect-secrets` (false positives only),
`pip-audit` on `lockfile`, `lockfile.dev` and the installed environment (clean
after aligning pip/setuptools with CI), and the real Docker escape suite
(17 passed).

Gate status: **not yet met** - all High findings are fixed, but Medium findings
remain (listed below with dispositions). P0.2 stays open until they are fixed or
explicitly accepted by the operator.

Update after the first CI pass on `main`: also fixed with regression tests -
configured container memory/CPU/PID limits are now wired into the policy,
`docker run` uses `--pull never`, mounts that *contain* a sensitive path (home,
root, `/etc`, the Docker socket) are rejected, rendered patch diffs are
redacted in both human and JSON output, and the FastAPI session dependency
closes its session (a leaked pooled connection exhausted the pool on macOS CI).
The cross-platform cleanup tests were made platform-explicit after CI caught
Windows/POSIX assumptions.

Further fixes in the same pass: container output is captured into temporary
files and only a bounded head is read back (a repository test can no longer
OOM the host); Windows no longer resolves bare executable names from the
repository working directory (`NODEFAULTCURRENTDIRECTORYINEXEPATH` plus a
fully-qualified `taskkill`); and subprocess output that reaches an exception
message is redacted, ANSI-stripped and flattened (git/gh errors can echo a
credential-bearing remote URL). `search_code` now reads only regular,
contained files (proven RED -> GREEN with a Windows junction); the wheelhouse
is sealed read-only after resolution; and the SQLite database, artifacts and
config are created owner-only on POSIX. The FastAPI session leak that
exhausted the pool on macOS CI is fixed with a regression test.

Still open, by deliberate decision: the scan path's host fallback (reported,
not fail-closed) is left as-is until an operator decides whether report-only
scans on Docker-less hosts should keep working; the JUnit report keeps its
fixed name (the read side is hardened); image digest pinning at run time,
`extra_args`/destination validation, proxy/index credential stripping, and
the Windows name-canonicalization edge cases remain.

## Fixed (with regression tests)

| Severity | Finding | Fix | Commit |
| --- | --- | --- | --- |
| High | Host cleanup joined C-quoted `git status` output onto the worktree and could `rmtree`/`unlink` outside it | Parse `git status -z`, reject absolute/`..`/escaping entries, delete by `lstat` (symlink removed as a link) | `d1c37f7` |
| High | `Artifact.path` from a restored DB was read/exported/deleted/copied unconfined | `confine_to_root`/`confined_artifact_path` enforced in registry read/export, lifecycle delete and backup copy | `6ee02dc`, `72ed027` |
| High | A Docker timeout killed only the client; the container kept running with the worktree mounted | Every run is named; timeout/cancel force-removes it with `docker rm -f` | `d9c3221` |
| High | Opt-in host dependency resolution ran `python -m pip` with the repository as cwd (repo `pip.py` would execute) | Neutral wheelhouse cwd plus `-P` | `2e6e699` |
| Medium | Host parsed a candidate-influenceable JUnit report (DTD/entity expansion, unbounded size, symlink/device read) | Bounded regular-file read with `O_NOFOLLOW`/`fstat`, reject DTD/ENTITY | `d1c37f7` |
| Medium | Redaction missed JSON-quoted keys and quoted multi-word values | Quote-aware key/value pattern; regression cases for both redactors | `089c2d7` |

## Open findings (disposition)

### Docker boundary

| Sev | Finding | Disposition |
| --- | --- | --- |
| Medium | Run image is a movable tag with no `--pull never`; a missing image is silently pulled | Pending: resolve to digest/ID at preflight and pass it to every run |
| Medium | Base/dev-service images are tags; scanner/apt installs are not hash-verified | Pending (documented residual T19) |
| Medium | `_validate_mount` is a denylist: `/`, home, `/var/run`, `/etc` pass; `FORBIDDEN_MOUNT_PATTERNS` is dead code | Pending: allowlist of permitted roots; validate destination/mode |
| Medium | Configured `cpu_limit`/`memory_limit_mb`/`process_limit` never reach the container | Pending: wire into `ContainerPolicy` or delete the fields and correct the docs |
| Medium | Scan path falls back to host execution under `runtime=docker` without failing the run | Pending decision: strict mode / exit 9, or mark the report incomplete |
| Medium | Container output is fully buffered before the cap is applied (host OOM) | Pending: stream to a bounded spool |
| Low | Proxy env forwarded into network-none containers; `PIP_INDEX_URL` may carry credentials | Pending: strip userinfo, do not forward proxies to isolated runs |
| Low | Tmpfs lacks `nodev`; no `--memory-swap`; image has no `USER`; `extra_args` appended after hardening | Pending hardening |
| Low | `--mount` source is comma-injectable in `isolated_behavior.py` | Pending |

### Host process boundary

| Sev | Finding | Disposition |
| --- | --- | --- |
| Medium | Bare executable names (`ruff`, `taskkill`, `docker`) resolve through the cwd on Windows; a repo-local binary can execute | Pending: absolute resolution that rejects cwd, or `NoDefaultCurrentDirectoryInExePath` |
| Medium | Repository-derived `target_file` passed to `ruff --fix`/`format` without path/option validation | Pending: `safe_relative_path`, reject leading `-`, pass `--` |
| Low-Med | Full parent environment inherited by git/patcher/docker/doctor children; no tree kill | Pending: `build_child_env()` and the broker's tree-kill wrapper |
| Low-Med | Scanner availability probes run on the host before the sandbox seam | Pending: probe through the executor |
| Low | `git status` on the trusted checkout without `assert_safe_git_config` | Pending |
| Low | `git add`/`git commit` without timeout | Pending |

### Secrets and tokens

| Sev | Finding | Disposition |
| --- | --- | --- |
| Medium | Patch diffs are displayed/JSON-printed unredacted (the engine claims render-time redaction that does not exist) | Pending |
| Medium | Raw subprocess stderr embedded in exception messages (git remote URLs can carry tokens) | Pending: `safe_message` everywhere |
| Medium | State/DB/artifact/backup files use default umask (world-readable on POSIX) | Pending: `0700`/`0600` + documented Windows ACL reliance |
| Low | API-key comparison not timing-safe; dev auth is broad | Pending (legacy API; `hmac.compare_digest`) |
| Low | Config-validation errors echo `api_key`; truncated PEM not redacted; camelCase keys missed; remote URL userinfo in argv | Pending |

### Filesystem and state

| Sev | Finding | Disposition |
| --- | --- | --- |
| Medium | Prefetch wheelhouse is `chmod 0o777` | Pending |
| Medium | `search_code` follows symlinks out of the worktree | Pending |
| Medium | JUnit report has a fixed name inside the untrusted worktree; pytest may follow a pre-existing symlink when writing | Read hardened; Pending: random report path outside the worktree |
| Medium | Audit-chain key creation is racy (fixed temp name, no `O_EXCL`) | Pending: `mkstemp` + `os.replace` + lock |
| Medium-Low | Windows name canonicalization (trailing dots/spaces, reserved names, ADS) before protected-path matching | Pending |
| Low | Restore rewrites only manifest-listed artifact rows | Pending: validate all rows |
| Low | `diff_ref` treated as a filesystem path in the API | Pending |
| Low | Artifact writes are not atomic | Pending |
| Low | `.git/config` safety check cached by mtime/size | Pending |
| Low | Audit timestamps are monotonic only within one process | Pending |
| Low | `remove_worktree` ownership check is a substring match | Pending |

## Documentation contradictions found

- `docs/security.md` says "nine" escape attempts; the table and threat model say seventeen (the suite itself is 17 tests).
- `docs/security.md` both claims the container path was proven live and that it was not live-tested; `supported-matrix.md` and `cli-reference.md` disagree too.
- `docs/threat-model.md` T15 claims subprocess timeouts/output caps/tree-kill and container resource limits that are not wired everywhere.
- T10 claims every child gets the `security/env.py` allowlist; only scanner, opencode and prefetch do.
- `sandbox/prefetch.py` claims it "can never run repository-controlled code on the host" (the High above contradicted it; now fixed for the resolver cwd).

## Evidence

- `bandit -q -r src`: 5 medium (B608 quoted-identifier SQL - safe; 2x B108 container tmpfs - false positive; B314 - fixed), 63 low (subprocess imports/usage).
- `detect-secrets scan`: only rule-name constants and a placeholder SHA.
- `pip-audit -r lockfile`, `-r lockfile.dev`, and the installed environment: no known vulnerabilities.
- `tests/integration/test_sandbox_escape_attempts.py`: 17 passed.
