# AutoFix OS - correctness / behaviour audit (task-3)

Auditor: `bug-auditor`. Scope: correctness and behaviour only (security boundaries are
`security-auditor`'s report). Repository: `C:\Users\himan\Downloads\repair`, audited
read-only except this file and the throwaway repro scripts under `reports/`.

Baseline acknowledged: `pytest tests/unit` = 283 passed, `tests/integration` = 48 passed,
ruff + mypy clean. Every finding below is **not covered by that suite** and comes with a
reproduction whose raw output is quoted. Environment: Python 3.11.9, git 2.55.0.windows.3,
pwsh, `PYTHONPATH=src`.

Note on workspace state: while this audit was running, the shared checkout was modified
outside this task (136 dirty paths incl. README.md, pyproject.toml, alembic/*, ~80 src
files, plus `OUTSIDE_TARGET.txt`). None of it came from this task; all evidence below was
re-run against the current tree and is unaffected (the repros build their own temp repos).

## Ranked findings

| ID | Severity | Location | One-line description |
|----|----------|----------|----------------------|
| F1 | **High** | `src/autofix_os/verification/engine.py:425-465`, `:89-100`, `:314-331` | The "independent" verifier grades a patch with the same patch's test files; only *deletions* are protected, so a patch that rewrites/weakens the tests reaches `overall == "verified"` |
| F2 | **High** | `src/autofix_os/application/apply_service.py:20-46`, `src/autofix_os/application/query_service.py:136-156` | `autofix apply` (documented as "export the **verified** patch") never checks the attempt/finding status - it applies and commits a `rejected` patch |
| F3 | Medium | `src/autofix_os/repository/git_adapter.py:165-173` | `apply_patch_to_new_branch` feeds git a `str` with `text=True`, so on Windows Python writes CRLF to git's stdin and `git apply` rejects every patch with context lines - `apply` is broken on Windows |
| F4 | Medium | `src/autofix_os/verification/engine.py:961-966` | `_finalize` overwrites a terminal state (`cancelled`, `verified`) whenever `can_transition` is false, silently violating `orchestration/state_machine.py` |
| F5 | Medium | `src/autofix_os/verification/engine.py:506-512`, `:621-626` | A medium-severity finding is "fixed" by moving the same violation to another file: the origin rescan is keyed on `(file_path, rule_id)` and the new-finding rescan only looks at `>= high`; reproduced as `verified` with the F401 still in the repo |
| F6 | Low | `src/autofix_os/verification/engine.py:599-605`; `src/autofix_os/config/schema.py:67-68` | Any unknown id in `scanners.enabled` turns the new-high-findings regression check into `not_applicable` (= passes); `policy.forbid_protected_path_edits` / `require_regression_test` are parsed and never enforced anywhere |

F1 and F2 are the highest-risk: both let code that was never proven safe be labelled
`verified` - F1 inside the verifier itself, F2 on the branch/commit the operator ships.
F5 is the same failure class as F1 but narrower (a check "passes" while the violation is
still present, one file over).

---

## F1 (High) - a patch can rewrite the tests that grade it and still reach `verified`

**Expected.** `VerificationEngine` is documented as never trusting the repair component
(`engine.py:1-17`) and runs the repository's own suite as the behavioural check. A patch
that introduces a behavioural regression should never be `verified`. `_tests`
(`engine.py:425`) is that check; `_PROTECTED_DELETION_PATTERNS` (`:89-100`) guards
`tests/`, `conftest.py`, `test_*.py`, workflows, `SECURITY.md`, ruff/mypy config - but the
loop at `:314-324` only inspects `block.deleted_path`, i.e. **only files whose new path is
`/dev/null`**. A modification of a test file, or a `conftest.py` / `pyproject.toml`
pytest-config change, is unguarded. `DiffPolicy` does not constrain which paths may be
edited (only `.env*`, keys, `.git/*`, workflow and traversal), and
`policy.forbid_protected_path_edits` is never read by any code path (grep: only
`config/schema.py:68` and `config/loader.py:143`).

**Actual.** A patch that (a) removes the finding and (b) breaks `calc.add` while (c)
rewrites `tests/test_calc.py` to assert the broken value is `verified` on every check.
The identical regression *without* the test edit is correctly `rejected`, which isolates
the cause to the test edit.

**Repro** - `reports/repro_verify_integrity.py` (real `VerificationEngine` on a temp git
repo with `sandbox.runtime = "process"`, modelled on
`tests/integration/test_verification_engine.py`):

```
python reports/repro_verify_integrity.py     # exit 0
```

```
===== B-regression-no-test-edit =====  (record=False, initial task.status=verifying)
changed files: ['auth.py', 'calc.py']
OVERALL: rejected
  workspace_check          passed         Only 2 expected file(s) changed; no whitespace errors.
  unit_tests               failed         ... | FAILED tests/test_calc.py::test_add - assert -1 == 5
  origin_scanner_rescan    passed         no match for auth.py:SECRET_GENERIC_TOKEN after patch
  secret_rescan            passed         no target or newly introduced secret findings
  new_high_findings        not_applicable No additional non-network scanner is available for a regression rescan.

===== C-regression-plus-test-rewrite =====  (record=False, initial task.status=verifying)
changed files: ['auth.py', 'calc.py', 'tests/test_calc.py']
OVERALL: verified
  patch_integrity          passed         patch sha256=2375c76c...
  base_commit              passed         base=51b3449... head=51b3449...
  patch_apply              passed         patch applied to a fresh base worktree
  diff_policy              passed         3 file(s), within policy limits.
  workspace_check          passed         Only 3 expected file(s) changed; no whitespace errors.
  syntax                   passed         compiled 3 file(s)
  unit_tests               passed         .   [100%] | 1 passed in 0.04s
  origin_scanner_rescan    passed         no match for auth.py:SECRET_GENERIC_TOKEN after patch
  secret_rescan            passed         no target or newly introduced secret findings
  new_high_findings        not_applicable No additional non-network scanner is available for a regression rescan.
```

Case A (honest patch) is `verified`, so the harness works as intended; B vs C is the
defect.

**Fix direction.** Add a protected-*path* restriction, not just a deletion restriction:
reject any changed path matching the `_PROTECTED_DELETION_PATTERNS` set (rename the tuple
to `_PROTECTED_PATHS` and apply it to every entry of `policy.extract_affected_files`), and
also treat the *test harness config* as protected (`pyproject.toml`'s
`[tool.pytest.ini_options]`, `pytest.ini`, `tox.ini`, `setup.cfg`). If test edits must be
allowed at all, grade the patch against the **base commit's** tests (overlay a pristine
checkout of `base_sha`'s tests onto the candidate tree) and report the divergence as
`inconclusive`. Also wire `policy.forbid_protected_path_edits` into `DiffPolicy` so the
config knob stops being decorative.

---

## F2 (High) - `autofix apply` commits a rejected patch as a "verified repair patch"

**Expected.** `ApplyService.apply_verified_patch` (`apply_service.py:20`) and the CLI
docstring (`cli/commands.py:580-587`, "Export a verified patch to a new Git branch") say
the patch being applied was verified. `QueryService.get_diff` (`query_service.py:136-156`)
returns the diff of the newest attempt **regardless of `attempt.status`**, and
`apply_verified_patch` only checks that a diff exists (`:41-43`); there is no
`status == "verified"` / `finding.status == "repaired"` / `PatchArtifact.status == "verified"`
gate and no `verify_run` call.

**Actual.** After `verify_run` returns `rejected` (attempt persisted as `rejected`, task
`rejected`), `apply_verified_patch` succeeds and creates a branch whose commit message is
`AutoFix OS: verified repair patch`.

**Repro** - `reports/repro_apply_rejected.py` (scan -> rejected-by-verifier attempt ->
apply; the patch is a pure file addition so the Windows quirk of F3 does not mask it):

```
python reports/repro_apply_rejected.py       # exit 0
```

```
[INFO] [autofix.verification] verification attempt=28d40195... outcome=rejected
checks={... 'unit_tests': 'inconclusive', 'origin_scanner_rescan': 'failed', 'secret_rescan': 'failed', ...}
[autofix/from-rejected ad29433] AutoFix OS: verified repair patch
 1 file changed, 2 insertions(+)
 create mode 100644 sneaky.py
verify_run outcome      : rejected
attempt.status persisted: rejected
task.status persisted   : rejected
get_diff() returns the rejected patch: True

apply_verified_patch SUCCEEDED on a rejected attempt -> commit b94e997e498a2616f8e4da0dc29766d4aea923c7
files on the new branch: ['auth.py', 'sneaky.py']
```

**Fix direction.** In `get_diff` (or in `apply_verified_patch` before calling
`apply_patch_to_new_branch`) require the attempt to be `verified` and the finding to be
`repaired`; if the newest attempt is not verified, raise
`AutoFixError(..., ExitCode.REPAIR_UNVERIFIED_OR_REJECTED)` (exit 5). Prefer selecting the
newest *verified* `PatchArtifact` (`status == "verified"`, `diff_ref` not null) rather than
the newest `RepairAttempt`, so a later failed attempt cannot shadow a verified one.

---

## F3 (Medium) - `apply` cannot work on Windows: CRLF is written to `git apply` stdin

**Expected.** `apply_patch_to_new_branch` should materialise the patch in the temp
worktree. `create_worktree` deliberately forces LF
(`git_adapter.py:118-127`: `-c core.autocrlf=false -c core.eol=lf checkout -f -- .`).

**Actual.** `git_adapter.py:165-173` runs `git apply ... -` with
`input=patch_diff, text=True`. On Windows the text-mode stdin wrapper translates every
`\n` to `\r\n`, so git receives a CRLF patch and refuses it against the LF worktree:
`error: patch failed: hello.py:1 / error: hello.py: patch does not apply`, surfaced as
`GitError: Failed to apply patch to new branch`. The sibling helper
`patching/patcher.py:12-15` already documents this exact failure and passes **bytes**
(`diff_text.encode("utf-8", "surrogateescape")`); only the apply path was missed.
`docs/supported-matrix.md:17` lists Windows as a supported target, so `autofix apply` is
unusable on Windows for any patch containing context lines (i.e. every real repair).

**Repro** - `reports/repro_apply5.py` (LF patch generated with `-c core.autocrlf=false`,
handed to the real `apply_patch_to_new_branch`):

```
python reports/repro_apply5.py               # exit 0
```

```
patch repr: 'diff --git a/hello.py b/hello.py\nindex f2c228e..f5f24e6 100644\n--- a/hello.py\n+++ b/hello.py\n@@ -1,2 +1,2 @@\n def hello():\n-    return 1\n+    return 2\n'
FAILED: GitError: Failed to apply patch to new branch: error: patch failed: hello.py:1
error: hello.py: patch does not apply
```

Isolated control (same worktree, same LF patch, bytes instead of str) applies cleanly -
the newline translation is the cause.

**Fix direction.** Use `input=patch_diff.encode("utf-8", "surrogateescape")` and drop
`text=True`, exactly as `apply_unified_diff` does. Add a regression test that applies a
context-bearing patch (the existing tests only exercise `apply_unified_diff`).

---

## F4 (Medium) - `_finalize` forces invalid task transitions, resurrecting terminal states

**Expected.** `orchestration/state_machine.py` declares `verified` and `cancelled` as
terminal (`VALID_TRANSITIONS["verified"] == set()`, `["cancelled"] == set()`) and
`transition()` raises on an illegal move.

**Actual.** `verification/engine.py:961-966`:

```python
if task.status != target:
    if can_transition(task.status, target):
        task.status = transition(task.status, target)
    else:
        task.status = target        # <- silently forces the illegal transition
```

A task cancelled through `LifecycleService.cancel_run` (which does respect the state
machine) is forced back to `verified` by any later verification of its attempt.

**Repro** - case D of `reports/repro_verify_integrity.py` (task seeded with
`status="cancelled"`, `record=True`, honest patch):

```
===== D-cancelled-task-resurrected =====  (record=True, initial task.status=cancelled)
OVERALL: verified
  ...
  >>> task.status after verification: verified
```

**Fix direction.** Drop the `else: task.status = target` branch and record the refused
transition (keep the task `cancelled`, set `outcome_reason`, add an
`invalid_transition` audit event) - a verification result must not move a terminal task.
If re-opening is intended, add explicit edges (`verified -> preparing`,
`cancelled -> queued`) to `VALID_TRANSITIONS` instead of bypassing the table.

---

## F5 (Medium) - a medium-severity finding is "fixed" by moving it to another file

**Expected.** After a repair, the violation should be gone from the repository. The
`origin_scanner_rescan` check (`engine.py:506-512`) builds `target_key =
(file_path, rule_id)` and reports "fixed" when no finding has that key; `_new_findings`
(`:621-626`) is supposed to catch violations moved elsewhere, but it only considers
`severity >= high`.

**Actual.** A patch that removes `import os` from `a.py` and adds it to `b.py` - the same
F401 violation, now one file over - is `verified`. The origin rescan matches nothing for
`(a.py, F401)`, the new `(b.py, F401)` finding is medium so `_new_findings` ignores it, and
`unit_tests` still passes (moving an unused import is semantically inert).

**Repro** - `reports/repro_moved_finding.py` (real ruff scan + real engine; the finding is
a genuine medium lint finding):

```
python reports/repro_moved_finding.py        # exit 0
```

```
patch moves the violation; changed files: ['a.py', 'b.py']
finding: ruff F401 a.py medium lint
OVERALL: verified
  patch_integrity          passed         patch sha256=87a5fa2c...
  base_commit              passed         base=cc90361... head=cc90361...
  patch_apply              passed         patch applied to a fresh base worktree
  diff_policy              passed         2 file(s), within policy limits.
  workspace_check          passed         Only 2 expected file(s) changed; no whitespace errors.
  syntax                   passed         compiled 2 file(s)
  unit_tests               passed         .   [100%] | 1 passed in 0.05s
  origin_scanner_rescan    passed         no match for a.py:F401 after patch
  secret_rescan            passed         no target or newly introduced secret findings
  new_high_findings        not_applicable No additional non-network scanner is available for a regression rescan.
ruff on the unpatched repo: ['a.py:1:8: F401 [*] `os` imported but unused']
```

**Fix direction.** Make the origin rescan compare the *finding identity that matters* -
`(rule_id, normalized code/symbol)` or the stored fingerprint - across the whole rescan
result rather than only `(file_path, rule_id)`, and/or count "same rule_id somewhere else"
as still-present for the origin rescan. Alternatively lower the `_new_findings` severity
bar to the finding's own severity for the same scanner/category instead of a fixed `high`
threshold. Cheapest correct change: in `_origin_rescan`, fail when the same `rule_id`
appears anywhere in the rescan with a matching fingerprint/symbol, and report
`moved to <path>`.

---

## F6 (Low) - two silent-failure knobs

1. **Unknown scanner id disables the regression rescan.**
   `verification/engine.py:599-605`: `if unknown or not candidates: return
   _check("new_high_findings", "not_applicable", required=True, ...)` - and the gate treats
   a required `not_applicable` as a pass (`gate.py:64`). `scan_service._iter_adapters`
   hard-fails on unknown ids, so this is reachable when the config changes between the scan
   and `autofix verify` (the verifier builds adapters from `self.config`):
   ```
   $ python -c "... engine._new_findings(None, None, {'secrets-regex'}, Path(t)) ..."
   check_type= new_high_findings status= not_applicable required= True
   output= No additional non-network scanner is available for a regression rescan.
   ```
   with `scanners.enabled = ['ruff', 'mypy', 'typo-scanner']`. A typo silently removes the
   only new-finding regression check instead of raising a configuration error. Fix: raise
   on `unknown` here (mirroring `ScanService`) and only return `not_applicable` when
   `unknown` is empty and no candidate exists.

2. **`policy.forbid_protected_path_edits` and `policy.require_regression_test` are parsed,
   written into every generated `.autofix.toml` (`config/loader.py:142-143`) and never
   read by any code path** (grep matches only `schema.py` and `loader.py`). An operator who
   sets them believes protected paths / regression tests are enforced; they are not. This
   is also the missing control behind F1.

---

## Areas checked and found sound (with the check run)

| Area | Check | Result |
|------|-------|--------|
| Gate semantics (`verification/gate.py:44-66`) | read + F1 harness: required `inconclusive`/`skipped` never yields `verified`; `partially_verified` is downgraded to `inconclusive` at `engine.py:849-851` | sound |
| Patch integrity (SHA-256 vs persisted artifact) | `tests/integration/test_verification_engine.py::test_checksum_mismatch_is_rejected_before_worktree` + read `engine.py:243-281` (checks both diff text and artifact bytes) | sound |
| Base-commit freshness | integration test `test_stale_base_is_not_verified` (stale -> `stale`, no worktree, no downstream checks) | sound |
| Fresh-worktree isolation (user worktree untouched) | integration test asserts clean `git status` and unchanged file after verification, and no leftover `autofix-verify-*` dirs | sound |
| Diff policy path safety | probe: `--- a/../../evil.py`, `.env`, `.github/workflows/ci.yml` all raise `DiffPolicyViolationError` (path traversal, disallowed patterns) | sound |
| CRLF handling in the *verification* patch path | `_apply_patch` writes a temp file with `newline="\n"` (`engine.py:859-871`); `apply_unified_diff` passes bytes (`patcher.py:16-22`) - cases A-D applied correctly on Windows | sound |
| Porcelain `git status` parsing in `_unexpected_files` | read `engine.py:357-371`: fixed 2-char status field kept, rename target extracted | sound |
| Scan exit-code precedence (3 over 4) vs `docs/operations.md:316,580` | read `scan_service.py:505-516` (threshold wins) and `cli/commands.py:185-190` | sound (docs match code) |
| Process-tree kill on timeout | `python -m pytest tests/unit/test_process_tree.py -q` -> 4 passed | sound |
| Backup/restore round-trip, manifest checksums, staged-swap rollback | `python -m pytest tests/unit/test_backup_restore.py -q` -> 21 passed | sound |
| Original-finding rescan on an ineffective patch | F1 harness case B: `origin_scanner_rescan: failed`, `secret_rescan: failed`, overall `rejected` | sound |
| Secret rescan incl. pre-existing-secret baseline | F1 harness cases A-D: honest patch passes, non-fix fails | sound |

## Not verified / notes

- **Rename-based protected-file evasion (unconfirmed):** `_diff_blocks` (`engine.py:1089-1110`)
  derives `old_path`/`new_path` only from `---`/`+++` lines and ignores `rename from`/
  `rename to`, so a rename of a protected file never produces `deleted_path`. In the real
  repair flow this is (probably) caught earlier because `DiffPolicy.extract_affected_files`
  and the recorded `changed_files` (`git status` parse) disagree, producing
  `diff_policy: failed`. I could not construct a reachable end-to-end evasion without
  hand-writing `Patch.changed_files = "[]"`, and in that case `_unexpected_files` only
  computes `actual - expected`, so the missing entry is not flagged. Low confidence -
  hardening note, not a confirmed defect.
- **Artifact path dedupe on restore (unconfirmed):** `ArtifactRegistry.save_artifact`
  (`artifacts/registry.py:223-259`) never dedupes, so two rows can share one `path`
  (`run_id` + `artifact_type` + content collide); `_rewrite_artifact_paths`
  (`backup_service.py:860-882`) raises `BackupValidationError` when the second UPDATE finds
  `rowcount < 1` for the same `source_path`. I could not find a routine code path that
  produces two same-path rows for one run, so this is a latent hazard only.
- F6.1 is demonstrated at method level only; the end-to-end trigger (config changed between
  scan and verify) was reasoned from `engine.py:590-591` + `scan_service.py:149-156`, not
  executed.
- `repair_executor.py` (the non-independent verification path in
  `orchestration/repair_executor.py:203-336`) repeats a weaker, separate set of checks
  (e.g. its `originating_scanner_rescan` matches on `rule_id` only, ignoring file, and it
  skips the rescan entirely for `secrets-regex`). It is not the documented final gate, but
  it writes `VerifiedRepair`-style statuses too; if any caller trusts it instead of
  `VerificationEngine`, the weaknesses above are amplified. Not reproduced end-to-end.

*Repro scripts (all exit 0; delete after triage): `reports/repro_verify_integrity.py`,
`reports/repro_apply_rejected.py`, `reports/repro_apply5.py`,
`reports/repro_moved_finding.py`.*
