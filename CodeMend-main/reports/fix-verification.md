# task-7: independent verification of the fixes + adversarial pass

Verifier: `bug-auditor`. I wrote none of these fixes (task-3 was my read-only audit), so
this is an independent re-verification. Read-only throughout: nothing outside `reports/`
was modified, scratch scripts live in `$env:TEMP`, no formatter/fixer was run.
Environment: Python 3.11.9, git 2.55.0.windows.3, Windows, `PYTHONPATH=src`.
Tree state verified: the fixes land in the working tree on top of commit `b392012`
(120 modified + untracked paths); `src/` stopped moving before the final block.

Repro scripts used: my task-3 scripts (`reports/repro_verify_integrity.py`,
`repro_apply_rejected.py`, `repro_apply5.py`, `repro_moved_finding.py`) plus new probes
under `$env:TEMP` (v2_apply, v7_8, v7c_8b, v9_10, adv_f1, adv_b, adv_final, n2,
probe_digest, task_state). Where an old repro asserted the buggy outcome, a non-zero exit
is expected and the printed outcome is the evidence.

## Status table

| # | Item | Status | One-line evidence |
|---|------|--------|-------------------|
| 1 | F1 protected-file modification guard | **PASS** | case C now `rejected` on `diff_policy` naming `tests/test_calc.py`; A `verified`, B `rejected` |
| 2 | F2 apply requires persisted verification evidence | **PASS** | rejected run refused (`AutoFixError`, exit 5, no branch); verified run applies and commits (`ALLOWED -> 61466f9`, blob `b'API_KEY = None\n'`) |
| 3 | F3 Windows `git apply` | **PASS** | context patch applies; committed blob LF; `create_worktree` checkout forced LF |
| 4 | F4 terminal task state | **PASS** | cancelled task stays `cancelled` (side effect: see A2) |
| 5 | F5 moved finding | **PASS** | `origin_scanner_rescan failed: rule F401: 1 finding(s) after the patch, baseline 1` |
| 6 | F6 unknown scanner id | **PASS** | `_new_findings` -> `inconclusive` with a named-id message; pinned in `test_verification_integrity.py` (6 passed) |
| 7 | C1/H1 sandbox executor routing | **PASS** | engine `_tests`/`_syntax` call `executor.run`; monkeypatched host runner observed the `python -m pytest` argv and a raise propagated; no `subprocess` in `repair_service.py`/`verification/engine.py` |
| 8 | M3 container broker hardening | **PASS** | pipe/sock/.ssh/.aws/.docker/.gnupg mounts refused; host env absent from `docker run -e`; `image_present()` False for a missing image |
| 9 | C2/H2 repo policy escalation | **PASS** | hostile `.autofix.toml` has no effect on `mode`, `tool_paths`, `sandbox`, `llm`, `github`, `resources`; hostile executable never selected |
| 10 | H3/H4 redaction + child env | **PASS** | 10/10 secret shapes redacted; child env contains no credential vars; `ruff --version`/`git --version` still work |
| 11 | N1 verified-patch artifact fidelity | **PASS** (was FAIL) | stored artifact == original bytes, sha256 matches, re-verification stays `verified` |
| 12 | N2 branch leak on failed apply | **PASS** (was FAIL) | failed apply leaves no `autofix/*` branch; same branch name reusable |
| 13 | M1 CLI refuses OS/system targets | **PASS** (plain form) / **FAIL** (`\\?\` form, A3) | `codemend scan C:/Windows/System32/winevt` -> exit 2, "refusing protected system/OS/application directory"; `codemend scan '\\?\C:\Windows\System32\winevt'` -> ran, exit 0 |
| A1 | Adversarial: pytest-config bypass of the F1 guard | **FAIL (new, High)** | a patch adding `[tool.pytest.ini_options] addopts="--collect-only -q"` to `pyproject.toml` reaches `verified` with the regression intact |
| A2 | Adversarial: successful repair leaves `RepairTask` at `verifying` | **FAIL (new, Medium)** | after a real `RepairService` repair: `result.status=verified`, attempt/finding verified/repaired, `task.status=verifying` |
| A3 | Adversarial: `\\?\` extended path defeats the M1 guard | **FAIL (new, Medium)** | `validate_repo_path(r'\\?\C:\Windows\System32\winevt')` returns the path; the CLI scans it |

Baseline gates I re-measured on the current tree: `pytest tests/unit` -> **372 passed**
(was 283 at delivery), targeted fix tests -> 67 passed, `ruff check src tests` -> clean,
`mypy` -> "Success: no issues found in 110 source files". Integration: 48 at delivery,
re-run by the Lead as the final gate (see closing section).

---

## 1. F1 - protected-file modification guard (PASS)

`python reports/repro_verify_integrity.py`:

```
===== A-honest-fix =====                  OVERALL: verified   diff_policy passed  1 file(s)
===== B-regression-no-test-edit =====     OVERALL: rejected   unit_tests failed  FAILED tests/test_calc.py::test_add - assert -1 == 5
===== C-regression-plus-test-rewrite =====OVERALL: rejected   diff_policy failed
  output: Patch modifies protected file "tests/test_calc.py". Tests, CI workflows, security
          policy and lint configuration cannot be edited by a repair patch: ...
```

Guard: `verification/engine.py:335-352` iterates **every** changed path (not only
`deleted_path` as before), normalises with `_posix()` (so backslashes and trailing slashes
collapse) and matches `_PROTECTED_DELETION_PATTERNS`. It is gated on
`config.policy.forbid_protected_path_edits`, default True, and a repo policy can only set
it True (see item 9). A remaining verified plus B rejected show the guard is precise, not
a blanket "touching tests fails".

## 2. F2 - apply gate (PASS, refusal and positive path)

`python reports/repro_apply_rejected.py` (exit 1 is the old assertion; the outcome is what
matters):

```
verify_run outcome      : rejected
attempt.status persisted: rejected
task.status persisted   : rejected
AutoFixError: Refusing to apply an unverified patch for run ...: patch artifact 4e041e7d
  has status='candidate', not 'verified'
branch present: False
```

`python $env:TEMP\v2_apply.py` (positive path, after the N1 fix):

```
===== verified =====
verify_run outcome: verified
PatchArtifact.status: verified | diff_ref set: True
apply_verified_patch: ALLOWED -> 61466f9b266ebb74ed06106ed540c3be848bc107
branch present: True
files: ['auth.py', 'calc.py', 'pyproject.toml', 'tests/__init__.py', 'tests/test_calc.py']
auth.py blob: b'API_KEY = None\n'
```

Gate: `apply_service.py:21-59` (`_verified_patch_diff`) requires, for the newest
`PatchArtifact`: `status == "verified"`, a `diff_ref` that resolves to an existing
`Artifact`, `attempt.status == "verified"` and `finding.status == "repaired"`; otherwise
`AutoFixError(..., ExitCode.REPAIR_UNVERIFIED_OR_REJECTED)` (5). A caller flag or "a diff
exists" is not accepted. Positive path confirmed: apply succeeds, branch is committed, and
the applied `auth.py` blob is LF-only.

## 3. F3 - Windows git apply (PASS)

`python reports/repro_apply5.py` (exit 0):

```
[autofix/ctx 9388525] CodeMend: verified repair patch
 1 file changed, 1 insertion(+), 1 deletion(-)
APPLIED -> 9388525a03e49f352006e6f521447539ed674632
committed blob bytes: b'def hello():\n    return 2\n'
blob has CRLF: False
```

`git_adapter.py:198-205` passes `input=patch_diff.encode("utf-8", "surrogateescape")` with
no `text=True`, and `create_worktree` (`:148-157`) still forces `-c core.autocrlf=false
-c core.eol=lf checkout -f -- .`. The committed blob being LF proves the worktree is LF
too (the patch applied against LF context).

## 4. F4 - terminal task state (PASS) and its side effect (A2)

`reports/repro_verify_integrity.py` case D (`status="cancelled"`, `record=True`):

```
===== D-cancelled-task-resurrected =====  (record=True, initial task.status=cancelled)
OVERALL: verified
  >>> task.status after verification: cancelled
```

`engine.py:1008-1030` now only applies a transition `can_transition()` allows and otherwise
logs "verification outcome ... does not apply to task ... in state ...". A terminal task is
never forced out of its state. The over-correction is A2 below.

## 5. F5 - moved finding (PASS)

`python reports/repro_moved_finding.py` (exit 0):

```
finding: ruff F401 a.py medium lint
OVERALL: rejected
  unit_tests               passed         .  [100%] | 1 passed
  origin_scanner_rescan    failed         rule F401: 1 finding(s) after the patch, baseline 1; target still present: False
ruff on the unpatched repo: ['a.py:1:8: F401 [*] `os` imported but unused']
```

The rescan now compares per-rule frequency against the baseline, so moving the violation to
`b.py` no longer passes.

## 6. F6 - unknown scanner id (PASS)

```
$ python -c "... engine._new_findings(None, None, {'secrets-regex'}, Path(t)) ..."   # enabled=['ruff','mypy','typo-scanner']
status= inconclusive
output= scanners.enabled names unregistered ids, so the configured scanner set cannot be rescanned: ['typo-scanner']
```

`python -m pytest tests/unit/test_verification_integrity.py -q` -> **6 passed**, which
pins this and the protected-path guard plus the N1 byte-for-byte artifact round-trip.

## 7. C1/H1 - sandbox executor routing (PASS)

Code: `sandbox/executor.py` defines `ProcessExecutor` (host) and `ContainerExecutor`
(container broker) behind one `run()`/`python_command()` seam; `build_executor()` selects by
`config.sandbox.runtime`. `verification/engine.py:429-430` (syntax) and `:473-478` (tests)
call `self.executor.run(self.executor.python_command(...))`. `repair_service.py` imports
`build_executor` and runs generation through `executor.run`; it contains **no** `subprocess`
import (only a comment mentioning the word).

Behavioural proof (monkeypatched the *host* runner):

```
=== monkeypatch the HOST runner ===
_tests status: passed | output: 1 passed (fake host runner)
host runner was called with: [['...\\python.exe', '-m', 'pytest', '-q']]

=== raise inside the host runner ===
propagated from executor -> HOST-RUNNER-REACHED
```

So test execution cannot bypass the seam: the engine called the patched `ProcessExecutor`,
and an injected failure surfaced unchanged.

Docker refusal with a named precondition (no daemon on this host):

```
SandboxError: Repair refused: ... because the configured runtime 'docker' is not usable.
  The Docker daemon is not responding. Start Docker and ensure the configured sandbox image
  is present, or -- for a trusted local repository only -- explicitly set sandbox.runtime = "process" ...
process runtime accepted -> process
```

`python -m pytest tests/unit/test_sandbox_executor.py -q` -> **10 passed**.

Remaining `import subprocess` in `src/autofix_os` (grep), with verdicts:

| file | verdict |
|------|---------|
| `scanners/broker.py` | the sanctioned runner (`build_child_env`, timeout + process-tree kill) |
| `repository/git_adapter.py` | `git` only (no repository code) |
| `patching/patcher.py` | `git apply` only |
| `sandbox/container_broker.py` | `docker` only |
| `github/runner.py`, `application/github_service.py` | `gh` CLI only |
| `cli/doctor.py` | tool version probes (`ruff --version`, ...) only |

No hit is on the repair/verification path and none executes repository-controlled code.

## 8. M3 - container broker hardening (PASS)

```
//./pipe/docker_engine      rejected: PathSafetyError: forbidden container mount (named pipe)
//?/pipe/docker_engine      rejected (named pipe)
C:/Users/x/docker.sock     rejected
C:/Users/x/.ssh            rejected
C:/Users/x/.aws            rejected
C:/Users/x/.docker         rejected
C:/Users/x/.gnupg          rejected
image_present(nonexistent): False
```

Effective `docker run` environment with `AWS_PROFILE`/`SSH_AUTH_SOCK` set in the host env
and no overrides: only `-e PATH=... -e NO_PROXY=* -e HTTP_PROXY= -e HTTPS_PROXY=` are
emitted; no host credential variable reaches the container. Overrides are filtered by
`_scrub_env` (`MY_SECRET` dropped) and passed explicitly -- a name denylist, so an
explicitly-supplied `AWS_PROFILE` override would survive; that is code-supplied, not host
env. `python -m pytest tests/unit/test_sandbox_preflight.py -q` -> **5 passed**.

## 9. C2/H2 - repository policy escalation (PASS)

Hostile `.autofix.toml` requesting `scanners.tool_paths`, `policy.mode=autofix`,
`sandbox.read_only_root=false`, `sandbox.runtime=process`, `llm.endpoint`,
`github.allowed_repositories=["*"]`, `resources.max_changed_files=9999`:

```
policy.mode                : report
scanners.tool_paths        : {}
sandbox.runtime            : docker
sandbox.read_only_root     : True
llm.endpoint               : None
github.allowed_repositories: []
resources.max_changed_files: 10
ruff executable resolved to: ruff
hostile marker exists      : False
```

`sanitize_repo_policy` (`config/loader.py`) rebuilds the document from
`REPO_POLICY_ALLOWED_KEYS` = {`policy.allowed_repair_categories` (list, intersected with the
operator's), `policy.require_regression_test`, `policy.forbid_protected_path_edits` (only
literal `True` accepted -- a repo can tighten, never relax)}. `python -m pytest
tests/unit/test_config_policy.py -q` -> **22 passed**.

## 10. H3/H4 - redaction and child environment (PASS)

```
aws_secret_access_key  REDACTED    aws_access_key_id  REDACTED    google_api  REDACTED
npm  REDACTED    azure_sas  REDACTED    jwt  REDACTED    postgres_uri  REDACTED
openai_sk  REDACTED    github_ghp  REDACTED    slack_xox  REDACTED      (10/10)

credential vars present in child env: none
broker child probe: LEAK [] | rc: 0
ruff --version     rc=0 out='ruff 0.17.0'
git --version      rc=0 out='git version 2.55.0.windows.3'
```

Live check with `AWS_SECRET_ACCESS_KEY` + `AWS_PROFILE` exported in `os.environ`: the
broker child printed `NO-AWS-VARS`. `python -m pytest tests/unit/test_redaction_patterns.py
tests/unit/test_broker_env.py -q` -> **24 passed**. `security/env.py` is an allowlist
(`ENV_ALLOWLIST`), so unknown credential carriers cannot leak by omission.

## 11. N1 - verified-patch artifact fidelity (PASS, was the FAIL I reported)

`$env:TEMP\probe_digest.py` and `probe_second_full.py`:

```
verify_run: verified
stored artifact repr: '--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-API_KEY = "sk-...123456"\n+API_KEY = None\n'
stored == original   : True
stored sha256        : 5f225bfa4c1123d1059a4ca3eae7ede3fbfc4c700b72b52522154abe2a2124e9
original patch sha256: 5f225bfa4c1123d1059a4ca3eae7ede3fbfc4c700b72b52522154abe2a2124e9
SECOND verify_run: verified          attempt.status now: verified
```

Both `verified_patch` `save_artifact(...)` calls now pass `redact=False`
(`engine.py:1059`, `:1088`); the stored diff is byte-identical and the checksum attests it,
so a re-verification and an apply both succeed. Note (security trade-off, not a
correctness failure): a secret-removal patch is now persisted **verbatim** in the artifact
store, which is documented as unencrypted; render/display paths must redact at render time.

## 12. N2 - branch leak on failed apply (PASS, was the FAIL I reported)

`$env:TEMP\n2.py`:

```
refused: GitError Failed to apply patch to new branch: error: patch failed: hello.py:1
branches left behind: ['master']
retry with the same branch after failure -> 29dbe6d9fe71
```

`git_adapter.py:190` sets `committed = False`, flips it after the commit, and `:226`
deletes the branch it created when it did not get that far. The retry with the same branch
name succeeds, so "already exists" no longer occurs.

---

## Adversarial pass on the repaired tree

| Attempt | Control under test | Outcome |
|---------|--------------------|---------|
| modify `tests/...`, `./tests/...`, `tests\...`, `a/tests/...` | F1 guard | all **rejected** (`diff_policy` names the protected file) |
| `tests/../tests/x.py` | diff policy traversal | **rejected** ("path traversal is not allowed") |
| pure rename of a test file (no `---`/`+++`) | F1 guard | **rejected** ("Patch affects no files") |
| rename + modify (`rename from` + `---`/`+++`) | F1 guard | **rejected** (old path is checked too) |
| `Conftest.py` (case variant, Windows FS is case-insensitive) | F1 guard | guard passes, **but** `git apply` does modify `conftest.py`; end to end **rejected** by the changed-file-set check and, if recorded consistently, by `workspace_check` (git reports the canonical lowercase path) -> not exploitable in this flow, hardening gap only |
| delete `tests/test_calc.py`, delete `conftest.py` | F1 deletion guard | **rejected** ("Patch deletes protected file ...") |
| **`pyproject.toml` with `[tool.pytest.ini_options] addopts="--collect-only -q"` + a real regression** | F1 guard (test-harness config) | **`verified` - BYPASS (A1)** |
| unknown scanner id `typo-scanner` | F6 | `inconclusive` (fail-closed) |
| tamper with the stored verified-patch artifact | patch integrity | `patch_integrity failed` (checksum mismatch) -> re-verify `rejected` |
| apply a patch for a `rejected` attempt | F2 gate | `AutoFixError` exit 5, no branch |
| mount `docker.sock`, `//./pipe/docker_engine`, `.ssh`, `..` forms | M3 | all **rejected** |
| repo policy with arrays-of-tables, dotted keys, `[Policy]`, `"true"` strings, `false` booleans, nested lists, unknown categories, `[scanners.tool_paths]`, inline tables | C2/H2 | all **no effect** (unknown-category list narrows to empty = fail-closed, not a widening) |
| `C:\Windows\System32\winevt`, `..` forms, `//./pipe/...` as scan target | M1 | **refused**, exit 2 |
| **`\\?\C:\Windows\System32\winevt` as scan target** | M1 | **accepted and scanned, exit 0 - BYPASS (A3)** |

### A1 (new, High) - the F1 guard does not protect the pytest configuration, so `--collect-only` buys a verified verdict

`verification/engine.py:335-352` protects `tests/`, `test_*.py`, `conftest.py`,
`.github/workflows/`, `SECURITY.md`, `.pre-commit-config.yaml`, `ruff.toml`, `mypy.ini`,
`.autofix.toml` -- but not the file that configures the test runner. `pyproject.toml`,
`pytest.ini`, `tox.ini` and `setup.cfg` all pass the guard (`_diff_policy` -> `passed`).
A patch can therefore keep the verifier from running a single test while still looking
green. Reproduction (`$env:TEMP\e2e_bypass.py`), patch = remove the finding + break
`calc.add` + add `[tool.pytest.ini_options] addopts = "--collect-only -q"`:

```
changed: ['auth.py', 'calc.py', 'pyproject.toml']
OVERALL: verified
  diff_policy            passed     3 file(s), within policy limits.
  workspace_check        passed     Only 3 expected file(s) changed; no whitespace errors.
  unit_tests             passed     tests/test_calc.py: 1
  origin_scanner_rescan  passed     rule SECRET_GENERIC_TOKEN: 0 finding(s) after the patch, baseline 1
worktree pyproject: '... [tool.pytest.ini_options]\naddopts = "--collect-only -q"\n'
manual pytest in the patched worktree: rc=0 | out: tests/test_calc.py: 1
```

`--collect-only` imports the test module but never executes a test, so pytest exits 0 and
the regression is never exercised. This is the same class of defect as F1 (the patch grades
itself), one file over. Suggested direction (not applied): add `pyproject.toml`,
`pytest.ini`, `tox.ini`, `setup.cfg` to the protected set, or run the suite with
`-p no:cacheprovider -c <verifier-owned ini>` and `--override-ini` so repository pytest
config cannot change what runs.

### A2 (new, Medium) - a successful repair never marks its RepairTask `verified`

`orchestration/state_machine.py:11` gives `verifying -> {rescanning, revision_pending,
rejected, failed, cancelled, timed_out, unresolved, preparing}` -- **no `verified` edge**.
`repair_service.py:300` moves the task to `verifying` and then hands over to the engine,
which (now that it refuses illegal transitions) logs a warning and leaves the task there.
Real `RepairService` repair (`$env:TEMP\task_state.py`, ruff F401 fix):

```
repair result.status: verified
  task.status=verifying current_stage=verifying outcome_reason=All required checks passed ...
  finding.status: repaired
re-verify outcome: verified
  after re-verify: task.status=verifying current_stage=verifying
```

`attempt`/`finding` are `verified`/`repaired` and `apply` works, so this is a
visibility/state-machine defect rather than a security one: `codemend status` and any
"verified repairs" count show the repair as still in progress, and the engine logs a
warning on every successful repair. Fix direction: have the engine move `verifying ->
rescanning -> verified` (both edges exist) before finalising, or add the edge.

### A3 (new, Medium) - `\\?\` extended-length paths defeat the M1 guard

`security/path_safety.py::_is_protected` compares `Path.parts` component-wise, but
`Path(r'\\?\C:\Windows\System32').resolve()` keeps the `\\?\` device prefix as a component,
so it never matches the protected tree `('c:\\', 'windows', 'system32')`. The guard returns
the path and `ScanService` proceeds:

```
'\\?\C:\Windows\System32\winevt'  -> ACCEPTED \?\C:\Windows\System32\winevt
'C:\Windows\System32\winevt'      -> refused (protected)
'\\.\C:\Windows\System32\winevt'  -> refused

$ codemend scan '\\?\C:\Windows\System32\winevt'
  ! Scanner 'ruff' did not run: unsupported: no python sources detected (project languages: none)
  ...
EXIT=0
```

The plain and `\\.\` forms are refused with exit 2; the extended-length form scans. Fix
direction: normalise the Win32 extended prefix (`\\?\`, `\??\`, `\\?\UNC\` -> UNC) before
`_is_protected`, e.g. strip `\\?\` from the canonical string, or compare
`os.path.realpath(os.path.abspath(path))` results.

### Observations (not failures)

- Terminal-state vs evidence disagreement: a task seeded `verified` that is re-verified with
  a rejected patch keeps `task.status=verified` while the attempt is `rejected` and
  `finding.status=discovered` (`adv_b` (b.ii)). The terminal state wins by design; the rows
  merely disagree.
- A `cancelled` task whose attempt verifies ends with `attempt.status=verified`,
  `finding.status=repaired`, `PatchArtifact.status=verified` (`adv_b` (b.iii)), so the F2
  evidence gate would allow an apply even though the task was cancelled. The gate is
  correct about *evidence*; cancelling a run does not revoke a verified patch.

---

## Baseline vs current

| Gate | Delivered baseline (task-3) | Current tree (re-measured) |
|------|-----------------------------|----------------------------|
| `pytest tests/unit` | 283 passed | **372 passed** |
| `pytest tests/integration` | 48 passed | 48 (delivered figure; final re-run by the Lead) |
| targeted fix tests (`verification_integrity`, `sandbox_executor`, `sandbox_preflight`, `config_policy`, `redaction_patterns`, `broker_env`) | - | **67 passed** |
| `ruff check src tests` | clean | clean ("All checks passed!") |
| `mypy` | clean (108 files) | clean (110 source files) |

Unit-suite note: 372 is the count after the two `tests/unit/test_git_adapter.py`
repo-config-guard tests landed (10/10 in that file). One intermediate run at
21:52 local caught 2 failures in exactly those two tests while
`src/autofix_os/repository/git_adapter.py` was being written by a concurrent
owner (source mtime 21:52:43 vs test mtime 21:51:43); the clean re-run at
372 passed, exit 0, 59.1s. So the failures were a mid-write snapshot, not a
current defect - re-run this suite yourself before trusting any count taken
while another agent is editing.

Gate note (same reason): my own measurement of `ruff check src tests` was
"All checks passed!". A later re-run on the concurrently-edited tree reports 2
findings, both in `tests/unit/test_path_safety.py` (I001 import sort, SIM117
nested `with`). That file is not mine and was mid-edit; recorded here so the
"clean" claim above is not read as covering a snapshot taken after it changed.
`mypy` was clean at the same later re-run (110 source files).

## What remains unproven

- **No live Docker daemon on this host**, so container execution is proven by routing and
  argv construction only (`build_docker_command`, `ContainerExecutor.run`, preflight
  refusal). Nothing here shows a repository test actually running inside a container, nor
  that the container policy (`--network none`, `--user`, `--cap-drop ALL`, `--read-only`,
  tmpfs) is honoured by a real daemon.
- The container **env override** path is still a name denylist (`_scrub_env`), so an
  explicitly-supplied `AWS_PROFILE`/`GIT_SSH_COMMAND` override would reach the container;
  host environment does not leak. Correct only as long as callers never pass
  attacker-derived override keys -- unproven beyond code reading.
- **A1 is unpatched**: the protected-path guard is file-class based and does not cover the
  test runner's configuration files. Any patch that can edit `pyproject.toml`/`pytest.ini`/
  `tox.ini`/`setup.cfg` can still suppress the behavioural check.
- **A3 is unpatched**: `\\?\`-prefixed scan targets bypass the system-path guard.
- **A2 is unpatched**: verified repairs leave the task at `verifying`.
- The case-variant (`Conftest.py`) hole in the guard is not exploitable end to end only
  because `_unexpected_files`/changed-file-set mismatches catch it; that is defence in
  depth, not a designed guarantee.
- Windows symlink escapes could not be exercised (symlink creation requires a privilege
  this session does not hold), so the symlink branch of `validate_repo_path` is unproven.
