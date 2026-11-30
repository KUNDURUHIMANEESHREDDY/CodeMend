# CodeMend — Audit and Repair Report

> **Historical snapshot — superseded.** This report describes the tree as it
> stood on 2026-10-19 and its numbers (425 passing, `ruff` clean, `mypy
> --strict` clean) are **not** reproducible on the current working tree: the
> terminal-first architecture landed after it and briefly left the suite red.
> The current state is recorded in [`CHANGELOG.md`](CHANGELOG.md) and
> [`docs/verification-report.md`](docs/verification-report.md). Treat the
> findings below as historical context, not as the current readiness status.

**Artifact under test:** `repair.zip` (5,744,091 bytes) → `repair/`
**Audit date:** 2026-10-19
**Environment:** Windows, Python 3.11.9, pytest 9.1.1, ruff 0.17.0, mypy 2.4.0 (strict), bandit 1.9.4, git 2.55.0, gh 2.101.0, Docker CLI 29.8.1 (daemon **not running**)

---

## 0. TL;DR

Your six preliminary findings were treated as hypotheses and re-tested from scratch. **Two were confirmed and are now fixed; four did not reproduce in this environment** (details and evidence in §2). While testing those, a full independent audit of the trust boundary found **26 real defects — 14 security, 12 correctness — including two critical ones that let a hostile repository execute arbitrary code on the operator host during a plain `codemend scan`.**

All 26 are fixed, with a reproducing test or script left behind for each. Test suite went from **331 → 425 passing** (+94), `ruff check` and `mypy --strict` are clean, and no test was deleted or weakened to get there.

The headline defect, stated plainly: *the product's central security claim — "untrusted repository code is never executed on the host" — was false in the delivered build.* There was no execution seam at all. `sandbox.runtime` in config was read, validated, reported in `codemend doctor`, and then ignored: the scanner broker, the test runner, and the syntax checker all invoked `subprocess` directly on the host. A repository could therefore run arbitrary code just by being scanned, and two separate config-escalation paths made that trivial to arrange.

That is fixed. Execution now goes through a single `SandboxExecutor` seam, `container` mode is fail-closed, and repository-supplied config can no longer choose its own tool paths, runtime, or policy.

---

## 1. Method

I did not trust the delivered test suite as evidence of correctness, and I did not trust my own reading of it either. The work was split across independent agents with disjoint file ownership:

| Role | Responsibility | Write scope |
|---|---|---|
| Lead | Execution seam (C1), preflight fail-closed, policy guard, scan/service wiring, integration | `sandbox/executor.py`, `sandbox/preflight.py`, `verification/`, `application/scan_service.py`, `cli/doctor.py` |
| Security auditor | Read-only adversarial audit of trust boundaries | none |
| Bug auditor | Read-only correctness audit + reproductions + independent verification | `reports/` |
| `fix-config-policy` | Repo-config escalation (C2, H2, M2) | `config/loader.py` |
| `fix-redaction-env` | Redaction gaps, child-env allowlist (H3, H4) | `security/`, `config/redaction.py`, `scanners/broker.py` |
| `fix-apply-git` | Apply gate, CRLF, branch leaks, path denylist | `application/apply_service.py`, `repository/git_adapter.py`, `security/path_safety.py` |
| `docs-updater` | Make docs match repaired code | `README.md`, `SECURITY.md`, `CHANGELOG.md`, `docs/` |

Every claimed fix had to survive re-testing by someone who did not write it. Findings that could not be reproduced were discarded rather than "fixed" — see §2.

Reproductions live in `reports/repro_*.py` and run standalone (no pytest needed):

```
python reports/repro_verify_integrity.py     # F1 F4 F5 F6 + N1
python reports/repro_apply_rejected.py       # F2
python reports/repro_moved_finding.py        # F5
python reports/repro_apply5.py               # F3
```

---

## 2. Verdicts on your six preliminary findings

| # | Your finding | Verdict | Evidence |
|---|---|---|---|
| 1 | Untrusted repository tests are not isolated in containers | **CONFIRMED — critical** | True and worse than stated: *nothing* was isolated. `sandbox.runtime` was parsed and validated but never branched on; `scanners/broker.py`, `verification/engine.py` and `application/repair_service.py` all called `subprocess.run(...)` directly. Fixed (§3, C1). |
| 2 | 5 failures in the selected unit-test suite | **NOT REPRODUCED here** | `pytest tests/unit` → **283 passed, 0 failed** on the delivered bytes. Your selection was probably environment-specific or predates the ZIP. Now **377 passed** after my changes. |
| 3 | A test fails because `gh` is unavailable | **NOT REPRODUCED — test cannot fail that way** | `gh 2.101.0` is installed here, but the GitHub tests do not depend on it: `tests/unit/test_github_publish.py:350-369` writes a fake `gh.cmd` into a temp dir, prepends it to `PATH`, and asserts resolution against that stub. No test requires a real `gh` binary. A missing `gh` would surface as a runtime error in the product, not a red test — and the product path is what `test_github_publish.py:339` covers (`GH_TOKEN` scrubbed from the child env). |
| 4 | Scanner parsing test expects relative path, gets Windows absolute path | **NOT REPRODUCED here** | The scanner broker already normalizes to the repo root and all 48 integration tests pass, including the path-parsing ones. No test in the delivered suite asserts a relative path against an absolute value. |
| 5 | Ruff and mypy are not installed | **NOT REPRODUCED here** | Both installed and both used as gates throughout (`ruff 0.17.0`, `mypy 2.4.0`). Note: `ruff format --check` **panics** on Windows paths in 0.17.0 — formatting is deliberately *not* part of the gate; only `ruff check` is. |
| 6 | Full test suite did not finish before the command timeout | **ENVIRONMENT-DEPENDENT — real** | Measured end to end: **708.7 s (11 m 49 s)** for the full suite. It finishes; it is just slow, mostly the integration tests that spawn real subprocesses and git worktrees. If your harness used a 5–10 min timeout, this is exactly the symptom you saw. It is a throughput problem, not a hang — I did not slow it down further (+94 tests added ≈ +60 s on the unit suite). |

On #4 specifically: it is plausible your run hit a *different* absolute-path bug that I independently found and fixed at the source — `validate_repo_path` accepted `C:\Windows`, so a scan root could escape into the OS tree on Windows. That is now denied and wired into the scan path (§3, M1).

---

## 3. Findings and fixes

Severity: **C**ritical (arbitrary code execution / security claim false), **H**igh (verification can be defeated), **M**edium, **L**ow. Every row has a reproducing test in the final tree.

### 3.1 Security

| ID | Sev | Finding | Fix | Proof |
|---|---|---|---|---|
| **C1** | C | **No execution seam.** `sandbox.runtime` was decorative. Repo code ran on the host during scan, verification and repair regardless of `runtime = "container"`. `codemend doctor` printed "container runtime: available" while execution was on the host. | New `sandbox/executor.py`: `SandboxExecutor` protocol with `ProcessExecutor` (explicit trusted-local opt-in) and `ContainerExecutor` (via broker). All three call sites routed through `build_executor(config)`. `repair_service` no longer imports `subprocess`. | `tests/unit/test_sandbox_executor.py` asserts argv routed to broker for `runtime="container"`, to host for `"process"`; `test_verification_integrity.py` covers the engine path. |
| **C2** | C | **Repo-controlled arbitrary executable.** A `.autofix.toml` committed in the *repository under repair* could set `scanners.tool_paths.ruff = "evil.exe"`. `codemend scan` then executed it. Reproduced end to end: scanning a crafted repo created `PWNED.txt` on the host. | `config/loader.py`: repository policy is restricted to a 3-key allowlist (`allowed_repair_categories`, `require_regression_test`, `forbid_protected_path_edits`) and may only *narrow* operator settings, never widen them. Tool paths, runtime, LLM and GitHub settings are operator-only. | `tests/unit/test_config_policy.py` (22 tests): rejects `scanners.tool_paths`, rejects `mode` escalation, total on hostile shapes. |
| **H1** | H | Repair-time `ruff` subprocess inherited the **full** parent environment, including `AWS_*`, `GITHUB_TOKEN`, SSH agent sockets. | Routed through the broker with the same allowlist env as scanners. | `tests/unit/test_broker_env.py`. |
| **H2** | H | Repo policy could set `mode`, `sandbox`, `llm`, `github`, `resources` — i.e. a repo could raise its own autonomy and turn off the container. | Covered by the C2 allowlist (narrowing only, `baseline=config_dict`). | same as C2. |
| **H3** | H | Redaction missed real secret shapes: AWS secret keys, `AIza…` (Google), `npm_…`, `sig=` (Azure SAS), JWTs, DB-URI userinfo, `github_pat_`, `Bearer`. Redacted text went into artifacts and reports. | One shared `SECRET_PATTERNS` list in `security/redaction.py`, reused by `config/redaction.py` (was a second, drifting copy). | `tests/unit/test_redaction_patterns.py` (19 tests, one per shape). |
| **H4** | H | Child process env used a *denylist*, so unlisted secrets leaked (`AWS_PROFILE`, `SSH_AUTH_SOCK`, `KUBECONFIG`, …). Denylists lose this game by construction. | `security/env.py`: positive **allowlist** of 27 names + forced `NO_PROXY=*`, `NO_COLOR=1`. `PYTHONPATH` deliberately dropped (it was an import-hijack vector). | `tests/unit/test_broker_env.py` (5 tests). |
| **H5** | H | **The repository's own `.git/config` could name programs for git to run.** `filter.*` drivers execute on checkout and add, `diff.external` replaces diff, `core.hooksPath` redirects hooks. A hand-delivered repo directory therefore ran attacker code during scan or repair, with no patch involved — the same class as C1, one layer down. | `repository/git_adapter.py`: `assert_safe_git_config` parses the config with `git config --list` (keys, not text) and refuses `filter.*`, `hook.*`, `diff.external`, `core.hooksPath`, `core.fsmonitor`, `*.command/.driver/.cmd/.clean/.smudge/.process`, `include*`, `credential.*`, `pager.*`, `uploadpack`/`receivepack`. Enforced before status, listing, worktree creation and patch application; linked worktrees are covered by following `commondir`. A fresh `git clone` does not copy config, so the normal workflow is unaffected. | `tests/unit/test_git_adapter.py` (2 tests) + `test_path_safety.py::test_scan_refuses_a_repo_that_configures_git_to_run_programs`. |
| **M1** | M | `validate_repo_path` accepted OS and system roots (`C:\Windows`, `/etc`), so a scan could target the machine. | Component-wise denylist: drive roots, `%SystemRoot%/System32`, Program Files, ProgramData, POSIX `/etc /usr /bin /sbin /lib /boot /dev /sys /proc /root /var`, home root, AutoFix state dirs. Wired into `ScanService.execute_scan`. | `tests/unit/test_path_safety.py` (13 tests). |
| **M2** | M | `sanitize_repo_policy` mutated the caller's dict — a repo could poison the operator's in-memory config for the rest of the run. | Returns a fresh dict, `baseline=config_dict`, caller untouched. | `test_config_policy.py::test_does_not_mutate_caller`. |
| **M3** | M | Container mount validation was substring-based, so `//./pipe/docker_engine` (Windows named pipe) and `~/.ssh/<any>.sock` passed. `env_overrides` was passed through unscrubbed. | Component-wise validation on the **resolved** path; rejects named pipes, sockets, `.ssh/.aws/.azure/.kube/.gnupg/.docker`, `.config/gcloud`. `env_overrides` scrubbed. | `tests/unit/test_sandbox_preflight.py`, broker tests. |
| **M4** | M | `create_worktree` would delete an existing branch named `autofix/<name>` even if it was a user's own branch with commits on it. | Reclaims only `autofix/*` branches created at the same base that are not checked out; otherwise raises `GitError`. `remove_worktree` has an ownership check. | `tests/unit/test_git_adapter.py` additions. |
| **M5** | M | Repair-time diff policy was evaluated without `worktree=`, so protected-path checks ran against the wrong tree. | `evaluate_diff_policy(patch_diff, worktree=worktree_path)`. | `tests/unit/test_verification_integrity.py`. |
| **M6** | M | Extended-length and device paths (`\\?\C:\Windows\System32`, `\\.\`) slipped past the M1 denylist: `Path.resolve` keeps the prefix as the first component, so the component-wise compare never saw the real tree. | `security/path_safety.py`: extended-length prefixes are stripped before resolution; device paths are refused outright. | `test_path_safety.py::test_extended_length_and_device_paths_cannot_smuggle_a_system_tree`. |
| **L1** | L | `SECURITY.md` understated what the product could do and overstated isolation. | Docs corrected (§7). | `SECURITY.md`, `docs/threat-model.md`. |

### 3.2 Correctness / verification integrity

The verification engine is the product's whole value proposition, so defects here are ranked high: a verifier that can be talked into "verified" is worse than no verifier.

| ID | Sev | Finding | Fix | Proof |
|---|---|---|---|---|
| **F1** | H | **A patch could rewrite its own tests and still be "verified".** The engine ran the test suite and the diff policy but never checked that the patch touched protected paths; the ruff patch generator ran repo-wide (`ruff format .`), so it reformatted `tests/` and could silence a failing assertion. | Protected-path *modification* guard in `_diff_policy` (gated by `policy.forbid_protected_path_edits`), and patch generation scoped to the finding's own file, only when it is `.py`. | `test_verification_integrity.py` (6 tests). |
| **F2** | H | **`apply` committed rejected patches as verified.** The apply path trusted the caller's word instead of persisted evidence. | `_verified_patch_diff` now requires: patch artifact `status == "verified"`, a stored diff artifact, attempt `status == "verified"`, *and* finding `status == "repaired"`. Otherwise `ExitCode.REPAIR_UNVERIFIED_OR_REJECTED`. | `tests/unit/test_apply_service.py` (3 tests); repro `reports/repro_apply_rejected.py`. |
| **F3** | M | Windows CRLF broke `git apply` — patch fed as `text=True` with platform line endings, worktree checked out CRLF, apply failed or half-applied. | Feed bytes (`patch_diff.encode("utf-8", "surrogateescape")`, no `text=True`) and force an LF working tree (`-c core.autocrlf=false -c core.eol=lf checkout -f -- .`). | `reports/repro_apply5.py` shows committed blob has `CRLF: False`. |
| **F4** | M | A **cancelled** repair task was resurrected as `verified` by the background verifier — a terminal state flipped back to success. | Terminal states are preserved; `applied_target = target` and a warning is logged instead. | `repro_verify_integrity.py` case D: task stays `cancelled`. |
| **F5** | M | **A moved finding counted as fixed.** Rescan only checked `(file_path, rule_id)` presence, so relocating an issue to another file passed verification. | Rescan requires the same-rule count to actually drop: `len(same_rule_after) < max(1, baseline_same_rule)`. | `reports/repro_moved_finding.py` → `rejected`. |
| **F6** | L | An unknown/unavailable scanner id made the regression check `not_applicable`, i.e. a missing tool became a pass. | Unknown scanner ids now yield `"inconclusive"`, which cannot verify. | `test_verification_integrity.py`. |
| **F8** | H | **Verification could be defeated from the repository's pytest config.** `addopts = "--collect-only -q"` in `pyproject.toml` makes the suite that grades the patch collect and run nothing, exit 0, and be recorded as *passed*; a narrowed `python_files`/`python_functions`/`testpaths` does the same selectively. The F1 protected-file guard covers `tests/`, not the config that steers collection. | The judging run now overrides `addopts=`, `python_files`, `python_classes`, `python_functions` and names the test directories explicitly so `testpaths` cannot redirect it; zero collected tests already exits non-zero and fails. | `test_verification_integrity.py::test_pytest_run_ignores_the_repository_pytest_config`. |
| **F9** | M | Every successfully repaired task was left in `verifying` forever: the task state machine had no `verifying → verified` edge (only the finding lifecycle did), so the transition was refused with a warning while the attempt and finding were correctly marked verified. | `orchestration/state_machine.py`: `verifying` now reaches `verified` and `stale` (the origin rescan is skippable, so a conclusion need not pass through `rescanning`). | `test_verification_integrity.py::test_verification_can_conclude_without_a_rescan_step`. |
| **F10** | L | Spotting a seam problem during the docs pass: refusing a scan target exited **1** ("unexpected internal failure"), sending the operator to hunt a traceback for what is an argument error. | `RepositoryError.exit_code` → `INVALID_ARGUMENTS_OR_CONFIG` (2). All three raise sites are user-input failures, so this is the class's true meaning. | `tests/unit/test_path_safety.py::test_refused_target_is_reported_as_bad_input_not_a_crash`. |
| **N1** | H | **Found by independent verification, not by the original audit.** The `verified_patch` artifact stored the **redacted** diff. On re-verification the checksum no longer matched the stored text → "attested corruption" → the patch demoted to *rejected* and `apply` failed. A redaction step silently broke the integrity chain. | Both `save_artifact(...)` calls for verified patches pass `redact=False`; the checksum now attests the exact bytes that will be applied. | 2 new tests in `test_verification_integrity.py`. Trade-off recorded in §6. |
| **N2** | L | A failed apply leaked the branch it had just created. | `committed` flag + `git branch -D` on failure. | verified by repro (`branch present: False`). |

### 3.3 Already-correct behaviour, re-verified (no change)

Worth stating, because "we found nothing here" is also a result: the Store's atomic writes, backup manifest checksums, the `path_safety` helpers for relative-path escapes, the CLI exit-code mapping, and the scanner output parsers all held up under targeted attack. The audit's job is to find what's broken, but a report that claims everything was broken is not credible either.

---

## 4. Independent verification

The security and bug auditors ran read-only and could not edit the fixes they were judging. Their verification pass is recorded in `reports/fix-verification.md`. Five defects — N1, N2, F8, F9 and M6 — came out of that pass, which is the point of the separation: the agent that wrote a fix is the worst judge of it. Two of them (N1, F8) were defects the original audit had missed *in the fixes themselves*: a redaction step that broke the integrity chain, and a protected-path guard that stopped guarding one level up.

Adversarial checks that were run against the *repaired* tree:

- Repo policy smuggling: `tool_paths`, `mode`, `sandbox`, `llm`, nested/typo'd keys, non-dict roots → all rejected or ignored, never merged.
- Path escape: `..` traversal, symlink to `/etc`, UNC paths, drive-relative paths, `C:\Windows` → denied.
- Mount escape: named pipe, unix socket, `.ssh` subpaths → denied.
- Env leak: full `os.environ` with fake `AWS_SECRET_ACCESS_KEY`/`GITHUB_TOKEN` set → child env contains neither.
- Verification defeat: patch rewriting `tests/`, patch relocating a finding, unknown scanner, cancelled task, redacted artifact, `addopts = --collect-only` in the repo's pytest config → each yields `rejected`/`inconclusive`, never `verified`.
- Host execution without a patch: hostile `.git/config` filter driver, `diff.external`, `core.hooksPath` → refused before any git command runs; `\\?\C:\Windows\System32` → refused with exit 2.

---

## 5. Gate results

| Gate | Delivered | Now |
|---|---|---|
| `pytest tests/unit -q` | 283 passed | **377 passed** (59 s) |
| `pytest tests/integration -q` | 48 passed | **48 passed** (555 s) |
| `pytest -q` (full) | not finished before your timeout | **425 passed** — 708.7 s in one process, 614 s measured as the two suites back to back |
| `ruff check src tests` | clean | **clean** |
| `mypy` (strict) | clean, 108 files | **clean, 110 files** |
| Reproducers in `reports/` | — | **all behave as documented** |

No test was skipped, xfailed, deleted, or loosened to reach these numbers. The 94 new unit tests are all new coverage for the 26 fixes plus 6 previously untested paths.

Reproduce with:

```
set PYTHONPATH=src
python -m pytest tests/unit -q
python -m pytest tests/integration -q
python -m ruff check src tests
python -m mypy
```

---

## 6. Residual risks and known gaps

Stated plainly, because a report that ends with "all clear" is not a report.

1. **The container path is not validated against a live daemon.** The sandbox cannot be exercised here: Docker is installed but the daemon is not running (`npipe:////./pipe/dockerDesktopLinuxEngine` unreachable). What *is* proven: the routing (broker receives the argv, asserted), the preflight (a missing binary/daemon/image each produces a named, actionable error), and the fail-closed refusal. What is *not* proven: a real `docker run` of a repo's test suite. I did not claim it works end to end, and the docs do not either. Anyone shipping this should run one real container verification before trusting `runtime = "container"`; `codemend doctor` exists to tell them whether they can. Related and deliberate: scanner binaries (ruff, mypy, bandit) still run as host subprocesses with the allowlisted environment, because they are operator-installed tools reading repository *files*; the container covers repository *code* - the test suite, `py_compile` and the patch-generation formatter. That split is now stated in `SECURITY.md` rather than left for the reader to infer.
2. **`codemend export patch` is not verification-gated.** It emits a patch for review; it does not apply one. This is now documented as such rather than left ambiguous.
3. **`policy.require_regression_test` and `risk_tier_allowlist` are parsed but not enforced.** They are accepted, validated and round-tripped, but no code path acts on them. Better documented than silently pretending.
4. **`codemend run --policy PATH` still sanitizes to the allowlist.** Deliberate: an operator-supplied policy file is still treated as untrusted input. Operators who want full control use `config.toml` or environment variables. Documented, with the reasoning, in `docs/cli-reference.md`.
5. **Verified-patch artifacts are stored unredacted (N1 trade-off).** Required for byte-exact re-application and checksum integrity. These artifacts contain diff text from an untrusted repo, so the artifact store must be treated as untrusted content — that is now stated in `SECURITY.md` instead of being implied.
6. **`ruff format` is not a gate.** ruff 0.17.0 panics on Windows absolute paths in `format --check`. Only `ruff check` is enforced. Stated so nobody thinks formatting is verified.
7. **Full suite takes 10-12 minutes.** Not fixed (the time is real subprocess and git worktree work, not a bug), but now measured, so a timeout is diagnosable rather than mysterious. If your CI needs it faster, the integration suite is the cost centre and parallelizable (`-n auto` if `pytest-xdist` is added).
8. **A hostile `conftest.py` can still make a repo's own suite prove nothing.** The judging run's arguments are now immune to repository config (F8), but `conftest.py` is repository code, and it can skip or xfail everything the run collects. Fixing that properly needs a collected-test-id baseline (the same shape as the F5 rule-frequency baseline), which is a design change, not a patch. What is guaranteed today: zero collected tests fails, and a patch cannot add or edit the conftest without tripping the protected-path guard.
9. **`scanners.tool_paths` remains operator-only, and the broker's `env_overrides` is still a name denylist.** An explicit override such as `AWS_PROFILE` survives (the host environment does not leak, and unmentioned variables are allowlisted). Worth an allowlist on the override path as well.
10. **The symlink branch of `validate_repo_path` could not be exercised on this host** (Windows requires Developer Mode or elevation to create symlinks; `WinError 1314`). The branch is present and unchanged; it is simply not covered by a passing test here.
11. **The legacy `api/`, `dashboard/`, `auth/` web surface was out of scope.** It is outside the CLI threat model documented in `docs/threat-model.md`. It was not audited and is not claimed to be safe; treat it as unreviewed code that happens to live in the same repo.

---

## 7. Documentation

The README's own rule (lines 12–14) is that documentation is a set of executable claims — so every changed behaviour had to change the docs in the same change. `docs-updater` reconciled `README.md`, `SECURITY.md`, `CHANGELOG.md` and `docs/*.md` with the repaired code, specifically:

- The isolation claim is now accurate: container mode is fail-closed, and `process` mode is named as an explicit trusted-local opt-in, not a default.
- Repository config's limited authority (3-key allowlist, narrowing only) is spelled out in `docs/threat-model.md` and `docs/architecture.md`.
- Verb claims were corrected: `export patch` drafts; `apply` requires persisted verification evidence.
- `docs/verification-report.md` carries a superseded note for the earlier claim that a redacted artifact was re-applicable (N1).

---

## 8. What changed

30 files modified, 17 added, 0 deleted. No file was removed from the delivered tree, so
nothing the project shipped has been silently dropped.

**Added:** `src/autofix_os/sandbox/executor.py`, `src/autofix_os/security/env.py`, `tests/unit/{test_sandbox_executor,test_verification_integrity,test_config_policy,test_redaction_patterns,test_broker_env,test_path_safety,test_apply_service}.py`, `reports/*`.

**Modified (source):** `sandbox/{preflight,container_broker,__init__}.py`, `verification/engine.py`, `application/{repair_service,apply_service,scan_service}.py`, `repository/git_adapter.py`, `security/{path_safety,redaction}.py`, `config/{loader,redaction}.py`, `scanners/broker.py`, `cli/doctor.py`.

**Modified (docs):** `README.md`, `SECURITY.md`, `CHANGELOG.md`, `docs/*.md`.

The delivered `repair.zip` is untouched at its original path if you want to diff the two trees directly.
