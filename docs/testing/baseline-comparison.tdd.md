# TDD Evidence Report: Baseline-vs-Candidate Judging

## 1. Source Scope & Acceptance Criteria

- **Objective:** make the verifier's verdict a *comparison* of the repository's
  own test suite against the pristine base commit, instead of a verdict derived
  from a single exit code.
- **Specification:** `RepoFixOS.md` §6.6 step 7 (line 311: "Regression checks and
  comparison with the baseline.") and §6.6 (line 314: "A test suite that was
  unavailable, skipped, or failed to start is **not** a pass."), plus §9.3
  (lines 489-494: run the checks against the base commit, and distinguish
  pre-existing failures from candidate-introduced failures).
- **Implementation under test:** `src/autofix_os/verification/engine.py`
  (`_pytest_run`, `_tests`, `_TestRun`, `_parse_pytest_report`, `_test_id`) and
  the gate in `src/autofix_os/verification/gate.py:49-71`.
- **Citation shorthand:** throughout this document `engine.py` means
  `src/autofix_os/verification/engine.py` (not `src/autofix_os/diagnosis/engine.py`
  or `src/autofix_os/planning/engine.py`), and `gate.py` means
  `src/autofix_os/verification/gate.py`.
- **Tests:** `tests/unit/test_baseline_comparison.py` (9 tests),
  `tests/unit/test_verification_integrity.py` (11 tests) and
  `tests/integration/test_verification_engine.py` (10 tests) - 30 tests in the
  three targeted files.
- **Core behaviour:** the same suite is run twice - once on the pristine base
  commit (the **baseline**), once on the reconstructed candidate (the
  **candidate**) - and the verdict is decided per test id.

---

## 2. The Behaviour

The verifier never trusts the component that produced a patch. It rebuilds the
candidate state in a fresh disposable worktree from the recorded base commit,
applies the persisted patch, and runs the repository's own suite there. The
same suite is run on the pristine base tree, and the two runs are compared
**per test id**, not by exit code:

| Situation | Verdict | Where |
|---|---|---|
| The candidate fails a test the baseline passed | `failed` - the candidate introduced the failure | `engine.py:989` (`newly_failing`), `engine.py:1039` |
| The candidate fails a test that already failed at the base commit | `passed` - the failure is *pre-existing* and is named in the report | `engine.py:992` (`pre_existing`), `engine.py:1009-1013` |
| The candidate does not execute a test the base commit executed | `failed` - the test was skipped away, deleted or never collected, and is named | `engine.py:977` (`missing`), `engine.py:1014-1018` |
| The candidate does not collect a test the base commit collected | `failed` - the test was dropped from the suite (a conftest-level collection drop) | `engine.py:980` (`dropped`), `engine.py:1019-1023` |
| The candidate collects a test but skips or xfails it, where the base commit ran it | `failed` - the test was silenced | `engine.py:983-987` (`silenced`), `engine.py:1024-1028` |
| The run produced no readable report, or executed nothing | `inconclusive` / `failed` - never a pass | `engine.py:842-872`, `engine.py:908-929` |
| The suite does not collect all the tests it defines (a silenced `conftest.py`) | `inconclusive` - the baseline proves nothing, so the repair is not certified | `engine.py:890` (the baseline), `engine.py:1052` (the candidate) |
| The baseline could not be established at all | `inconclusive` - nothing can be attributed to the candidate | `engine.py:908-929` |

The comparison is made on the **collected** test map: both runs record every
test id they collected and the outcome pytest reported for it (`passed`,
`failed`, `error` or `skipped`), so a test the candidate silenced or dropped
is visible next to the failing set (`engine.py:227-229`, `engine.py:270-306`).
A test that is new in the candidate is fine; a test that is *gone* is not
"newly passing" - it is named as vanished (`engine.py:988`, `engine.py:991`).

The comparison itself is written into the check output, so an operator can
read *why* the verdict was reached: `baseline failing (n)`, `candidate failing
(n)`, `newly failing (n)`, `newly passing (n)`, `missing from candidate (n)`,
`dropped from collection (n)`, `silenced by the candidate (n)`
(`engine.py:993-1033`). The same detail is published in the report payload as
`baseline_result` / `candidate_result` (`engine.py:128-151`) and persisted on the
verification-check row (`engine.py:1627`).

A comparison between two runs cannot see a suite that is silent in *both*.
That is what the **static test inventory** is for: the judging run pins the
collection patterns itself (`engine.py:673-678`), so the tests the suite
*should* contain are computable from the AST without trusting the
repository's own pytest configuration (`engine.py:328-375`). A file that
defines tests but contributes fewer collected ids than it defines means the
suite is not collecting its own tests - the verdict is then `inconclusive`,
never `verified` (`engine.py:890`, `engine.py:1052`).

The check details also name the runtime the judging suite actually ran under
(`engine.py:1082-1090`): a repair certified in the trusted-local mode says
so.

---

## 3. The User Journey It Protects

An operator points the tool at a repository that is *already red* and asks for
one finding to be repaired. The tool must give a truthful answer:

1. **Measure the truth first.** The suite is run on the pristine base commit in
   a disposable worktree, so "this test was already broken" is a fact, not a
   guess (`engine.py:1489-1499`, `engine.py:761-794`).
2. **Rebuild the candidate independently.** The patch is applied to a fresh
   checkout of the same base commit and the same suite is run there.
3. **Compare, and report the comparison.** The operator sees the pre-existing
   failures, the newly failing tests, the tests that vanished, and the raw
   detail of both runs.

What the operator must never be shown:

- `verified` for a candidate that broke a test that used to pass;
- `verified` for a candidate that made a test disappear instead of fixing it;
- `verified` for a run that could not be classified at all.

The gate closes that last door independently of the comparison: a required
check that is `failed` rejects the attempt, and a required check that is
`inconclusive` never yields `verified` (`gate.py:63-71`).

---

## 4. Implemented Mechanisms

| Mechanism | Implementation |
|---|---|
| One pytest invocation, classified from a JUnit report | `engine.py:646-707` (`_pytest_run`) |
| Usable exit codes: `0`, `1`, and `2` (interrupted / collection error) with a readable report | `engine.py:108` (`_USABLE_EXIT_CODES`), `engine.py:234-238` (`_TestRun.ok`) |
| Test identity keyed on the file that holds the test | `engine.py:255-267` (`_test_id`) - the JUnit `classname` is the *module path* and shifts when an `__init__.py` appears, so only its last component is kept |
| The report keeps the `file` attribute | `engine.py:678` (`-o junit_family=legacy`); the default `xunit2` family drops it |
| Per-test sets: failing ids, executed count, executed ids | `engine.py:270-306` (`_parse_pytest_report`) |
| The collected test map: every collected id and its outcome (`passed`/`failed`/`error`/`skipped`) | `engine.py:227-229` (`_TestRun.collected`), `engine.py:289-306` |
| The comparison and the named report lines | `engine.py:975-1039` |
| The collected-map regressions: dropped, silenced, vanished | `engine.py:980`, `engine.py:983-988`, gate at `engine.py:1039` |
| The legacy (no baseline) branch | `engine.py:837-883` |
| The candidate's share of the wall-clock budget | `engine.py:825-831` |
| The judging argv: no cwd injection, the tree under test is the only import path | `engine.py:667-684` (`-P`, `-o pythonpath=.`, `-o junit_family=legacy`, `--rootdir=<worktree>`, plus the pinned collection rules) |
| The baseline run's own artifacts are removed again | `engine.py:727-759` (`_pytest_run_clean`, `_untracked_paths`) |
| A stale baseline branch is removed before the checkout | `engine.py:785-786` |
| The baseline is measured once per (repository, base commit) | `engine.py:408`, `engine.py:1489-1499` |
| Baseline and candidate detail reach the report | `engine.py:128-151`, `engine.py:1627` |
| The scanner rescan runs inside the sandbox seam scope | `engine.py:69` (the import), `engine.py:1093-1104` (`_run_scanner`) |
| The pinned collection patterns, shared by the judging argv and the inventory | `engine.py:113-115` |
| The static test inventory: the test functions each collected file defines | `engine.py:328-375` (`_count_defined_tests`, `_static_test_inventory`) |
| The silence check: the files that define tests the run did not collect | `engine.py:379-387` (`_silenced_files`), `engine.py:890` (the baseline), `engine.py:1052` (the candidate) |
| The runtime the judging suite ran under, named in the check details | `engine.py:1082-1090` (`_runtime_note`) |

---

## 5. Test Guarantees & Verification Matrix

| # | What is Guaranteed | Test File & Target | Test Type | Result | Evidence Command |
|---|--------------------|---------------------|-----------|--------|------------------|
| 1 | pytest exit 2 with a readable report is a usable baseline (a collection error is pre-existing, not fatal) | `tests/unit/test_baseline_comparison.py::test_exit_two_with_a_readable_report_is_a_usable_baseline` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 2 | A pytest exit code outside `0/1/2` is still not a usable baseline | `tests/unit/test_baseline_comparison.py::test_exit_four_is_still_not_a_usable_baseline` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 3 | A test the base commit executed but the candidate did not is named and fails the gate | `tests/unit/test_baseline_comparison.py::test_a_test_missing_from_the_candidate_is_named_and_fails` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 4 | Test ids key on the test file, not on the rootdir module path | `tests/unit/test_baseline_comparison.py::test_ids_key_on_the_file_not_the_rootdir_module_path` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 5 | The verification output exposes the baseline and the candidate detail | `tests/unit/test_baseline_comparison.py::test_report_exposes_baseline_and_candidate_detail` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 6 | The legacy no-baseline branch without a readable report is inconclusive | `tests/unit/test_baseline_comparison.py::test_legacy_branch_without_a_readable_report_is_inconclusive` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 7 | The legacy no-baseline branch that executed nothing is failed | `tests/unit/test_baseline_comparison.py::test_legacy_branch_that_executed_nothing_is_failed` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 8 | The judging argv disables cwd injection (`-P`) and puts the tree under test on the import path explicitly | `tests/unit/test_baseline_comparison.py::test_judging_argv_disables_cwd_injection` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 9 | The candidate's timeout is reduced by the time the baseline run consumed | `tests/unit/test_baseline_comparison.py::test_candidate_timeout_is_reduced_by_the_baseline_cost` | unit | PASS | `python -m pytest tests/unit/test_baseline_comparison.py` |
| 10 | The repository's own pytest configuration cannot neuter the judging run | `tests/unit/test_verification_integrity.py::test_pytest_run_ignores_the_repository_pytest_config` | unit | PASS | `python -m pytest tests/unit/test_verification_integrity.py` |
| 11 | A patch that rewrites the suite that grades it is rejected | `tests/unit/test_verification_integrity.py::test_diff_policy_rejects_a_patch_that_edits_its_own_tests` | unit | PASS | `python -m pytest tests/unit/test_verification_integrity.py` |
| 12 | A pre-existing failure at the base commit is pre-existing, not fatal, and is persisted | `tests/integration/test_verification_engine.py::test_preexisting_failure_is_preexisting_not_fatal` | integration | PASS | `python -m pytest tests/integration/test_verification_engine.py` |
| 13 | A candidate that breaks a passing test is rejected (exit 5) | `tests/integration/test_verification_engine.py::test_candidate_breaking_a_passing_test_is_rejected` | integration | PASS | `python -m pytest tests/integration/test_verification_engine.py` |
| 14 | An unrunnable baseline is inconclusive - never verified | `tests/integration/test_verification_engine.py::test_unrunnable_baseline_is_inconclusive` | integration | PASS | `python -m pytest tests/integration/test_verification_engine.py` |
| 15 | An already-patched worktree still gets a baseline, measured on a throwaway checkout of the base | `tests/integration/test_verification_engine.py::test_already_patched_worktree_still_gets_a_baseline` | integration | PASS | `python -m pytest tests/integration/test_verification_engine.py` |
| 16 | A behavioural repair without any test suite is inconclusive | `tests/integration/test_verification_engine.py::test_missing_tests_make_behavioral_repair_inconclusive` | integration | PASS | `python -m pytest tests/integration/test_verification_engine.py` |
| 17 | The candidate is reconstructed in a fresh worktree; the user's working tree is never touched | `tests/integration/test_verification_engine.py::test_verification_reconstructs_and_reports_verified` | integration | PASS | `python -m pytest tests/integration/test_verification_engine.py` |
| 18 | The files that decide how the judging run executes (`conftest.py`, `pytest.ini`, `pytest.py`, ...) are always protected | `tests/unit/test_security_paths.py::test_always_protected_patterns_cover_the_judging_run` | unit | PASS | `python -m pytest tests/unit/test_security_paths.py` |
| 19 | The run records the outcome of every collected test, not only the failures | `tests/unit/test_collected_test_ids.py::test_the_run_records_the_outcome_of_every_collected_test` | unit | PASS | `python -m pytest tests/unit/test_collected_test_ids.py` |
| 20 | A test the candidate skips (or xfails) where the base commit ran it is a named regression | `tests/unit/test_collected_test_ids.py::test_a_test_the_candidate_skips_is_a_named_regression` | unit | PASS | `python -m pytest tests/unit/test_collected_test_ids.py` |
| 21 | A test the candidate no longer collects is a named regression | `tests/unit/test_collected_test_ids.py::test_a_test_dropped_from_collection_is_a_named_regression` | unit | PASS | `python -m pytest tests/unit/test_collected_test_ids.py` |
| 22 | A baseline failure the candidate drops does not read as "newly passing" | `tests/unit/test_collected_test_ids.py::test_a_baseline_failure_the_candidate_drops_is_not_newly_passing` | unit | PASS | `python -m pytest tests/unit/test_collected_test_ids.py` |
| 23 | A test skipped in both runs is not the candidate's doing | `tests/unit/test_collected_test_ids.py::test_a_test_skipped_in_both_runs_is_not_a_regression` | unit | PASS | `python -m pytest tests/unit/test_collected_test_ids.py` |
| 24 | A test that is new in the candidate is fine | `tests/unit/test_collected_test_ids.py::test_a_new_test_in_the_candidate_is_fine` | unit | PASS | `python -m pytest tests/unit/test_collected_test_ids.py` |
| 25 | The scanner rescan runs inside the sandbox seam scope | `tests/unit/test_verification_integrity.py::test_the_scanner_rescan_runs_inside_the_sandbox_seam_scope` | unit | PASS | `python -m pytest tests/unit/test_verification_integrity.py` |
| 26 | A suite that collects only part of itself is inconclusive - the baseline proves nothing | `tests/unit/test_silenced_suite.py::test_a_suite_that_collects_only_part_of_itself_is_inconclusive` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 27 | A suite that collects nothing at all is inconclusive | `tests/unit/test_silenced_suite.py::test_a_suite_that_collects_nothing_at_all_is_inconclusive` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 28 | A suite that collects its own tests is not flagged | `tests/unit/test_silenced_suite.py::test_a_suite_that_collects_its_tests_is_not_flagged` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 29 | An individually skipped test still counts as collected | `tests/unit/test_silenced_suite.py::test_an_individually_skipped_test_still_counts_as_collected` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 30 | A class that opts out of collection (`__test__ = False`) is not counted | `tests/unit/test_silenced_suite.py::test_a_class_that_opts_out_of_collection_is_not_counted` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 31 | A version-guarded test nested in a conditional is not counted | `tests/unit/test_silenced_suite.py::test_a_version_guarded_test_is_not_counted` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 32 | A parametrized test collects more ids than it defines and is not flagged | `tests/unit/test_silenced_suite.py::test_a_parametrized_test_collects_more_ids_than_it_defines` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |
| 33 | The judging runtime is surfaced in the check details | `tests/unit/test_silenced_suite.py::test_the_judging_runtime_is_surfaced_in_the_check_details` | unit | PASS | `python -m pytest tests/unit/test_silenced_suite.py` |

---

## 6. RED and GREEN Evidence

**RED (observed, before the implementation):**

```
$ python -m pytest tests/unit/test_baseline_comparison.py tests/unit/test_verification_integrity.py tests/integration/test_verification_engine.py -q
FAILED tests/unit/test_baseline_comparison.py::test_exit_two_with_a_readable_report_is_a_usable_baseline
FAILED tests/unit/test_baseline_comparison.py::test_a_test_missing_from_the_candidate_is_named_and_fails
FAILED tests/unit/test_baseline_comparison.py::test_ids_key_on_the_file_not_the_rootdir_module_path
FAILED tests/unit/test_baseline_comparison.py::test_report_exposes_baseline_and_candidate_detail
FAILED tests/unit/test_baseline_comparison.py::test_legacy_branch_without_a_readable_report_is_inconclusive
FAILED tests/unit/test_baseline_comparison.py::test_legacy_branch_that_executed_nothing_is_failed
FAILED tests/unit/test_baseline_comparison.py::test_judging_argv_disables_cwd_injection
FAILED tests/unit/test_baseline_comparison.py::test_candidate_timeout_is_reduced_by_the_baseline_cost
8 failed, 22 passed in 35.32s
```

**GREEN (observed, after the implementation):**

```
$ python -m pytest tests/unit/test_baseline_comparison.py tests/unit/test_verification_integrity.py tests/integration/test_verification_engine.py -q
..............................                                           [100%]
30 passed in 33.53s
```

**Second wave - the collected test map and the seam scope (RED -> GREEN):**

```
$ python -m pytest tests/unit/test_collected_test_ids.py tests/unit/test_verification_integrity.py -q
FAILED tests/unit/test_collected_test_ids.py::test_the_run_records_the_outcome_of_every_collected_test
FAILED tests/unit/test_collected_test_ids.py::test_a_test_the_candidate_skips_is_a_named_regression
FAILED tests/unit/test_collected_test_ids.py::test_a_baseline_failure_the_candidate_drops_is_not_newly_passing
FAILED tests/unit/test_verification_integrity.py::test_the_scanner_rescan_runs_inside_the_sandbox_seam_scope
4 failed, 14 passed in 5.50s
```

```
$ python -m pytest tests/unit/test_collected_test_ids.py tests/unit/test_verification_integrity.py tests/unit/test_baseline_comparison.py -q
...........................                                              [100%]
27 passed in 2.85s

$ python -m pytest tests/integration/test_verification_engine.py -q
..........                                                               [100%]
10 passed in 137.21s (0:02:17)
```

**Third wave - the static test inventory and the judging runtime (RED -> GREEN):**

```
$ python -m pytest tests/unit/test_silenced_suite.py -q
FAILED tests/unit/test_silenced_suite.py::test_a_suite_that_collects_only_part_of_itself_is_inconclusive
FAILED tests/unit/test_silenced_suite.py::test_a_suite_that_collects_nothing_at_all_is_inconclusive
FAILED tests/unit/test_silenced_suite.py::test_the_judging_runtime_is_surfaced_in_the_check_details
3 failed, 5 passed in 13.77s
```

```
$ python -m pytest tests/unit/test_silenced_suite.py -q
........                                                                 [100%]
8 passed in 15.73s

$ python -m pytest tests/unit/test_collected_test_ids.py tests/unit/test_baseline_comparison.py tests/unit/test_verification_integrity.py tests/unit/test_silenced_suite.py -q
...................................                                      [100%]
35 passed in 3.45s

$ python -m pytest tests/integration/test_verification_engine.py -q
..........                                                               [100%]
10 passed in 90.77s (0:01:30)
```

Per behaviour - what the RED was, and what closed it:

| # | Behaviour | RED (before) | GREEN (after) |
|---|-----------|--------------|---------------|
| 1 | pytest exit 2 with a readable report is a usable baseline | `_TestRun.ok` accepted only exit `0`/`1` (`engine.py:234-238`), so an exit-2 run was "not ok" and the baseline branch reported *"The baseline suite could not be established"*. The test asserted `baseline.ok` and that the check is `passed` with the pre-existing failure named. | Exit `2` joined the usable codes (`engine.py:108`); the pre-existing failure is reported and the check is `passed`. `test_exit_two_with_a_readable_report_is_a_usable_baseline` PASS. |
| 2 | A test missing from the candidate is named and fails | The run only kept the *failing* ids and a count - there was no set of executed ids to compare, so the test could not even be constructed (`_TestRun` had no `executed_ids` field) and the missing test was invisible to the gate. | `_TestRun.executed_ids` (`engine.py:227`), filled by `_parse_pytest_report` (`engine.py:289-306`); `missing = baseline.executed_ids - candidate.executed_ids` (`engine.py:977`) is named in the report and fails the check (`engine.py:1039`). `test_a_test_missing_from_the_candidate_is_named_and_fails` PASS. |
| 3 | Test ids key on the file, not the rootdir module path | `_test_id` returned `f"{classname}::{name}"` - the module path - so adding a `tests/__init__.py` shifted the id and the candidate's failure no longer matched the baseline's id ("newly failing (1)" instead of "newly failing (0)"). | `_test_id` keys on the report's `file` attribute and keeps only the last component of the classname (`engine.py:255-267`); the report is written with the legacy JUnit family so the `file` attribute exists (`engine.py:678`). `test_ids_key_on_the_file_not_the_rootdir_module_path` PASS. |
| 4 | Baseline and candidate detail is exposed in the report | `AttemptVerification.to_dict()` published no `baseline_result` / `candidate_result`, so the payload had no such key. | Both fields are published (`engine.py:145-151`) and persisted on the verification-check row (`engine.py:1627`). `test_report_exposes_baseline_and_candidate_detail` PASS. |
| 5 | The legacy no-baseline branch is inconclusive without a readable report | The branch returned `passed` whenever the exit code was `0`, so a run whose report could not be read was reported as a pass. | A missing report is `inconclusive` (`engine.py:842-854`). `test_legacy_branch_without_a_readable_report_is_inconclusive` PASS. |
| 6 | The legacy no-baseline branch is failed when nothing executed | Observed assertion: `AssertionError: 1 passed` / `assert 'passed' == 'failed'` - a run in which every test was skipped was reported as a pass. | "Nothing executed" is `failed` (`engine.py:855-872`). `test_legacy_branch_that_executed_nothing_is_failed` PASS. |
| 7 | The judging argv disables cwd injection | Observed assertion: `AssertionError: ['-m', 'pytest', '-q', '--junit-xml=.autofix-pytest.xml', '-p', 'no:cacheprovider', ...]` / `assert '-m' == '-P'`. The interpreter prepended the worktree to `sys.path`. | The argv starts with `-P` and adds `-o pythonpath=.` so the tree under test is on the import path *explicitly* (`engine.py:667-684`). `test_judging_argv_disables_cwd_injection` PASS. |
| 8 | The candidate timeout is reduced by the baseline cost | Observed assertion: `AssertionError: 900` / `assert 900 == (900 - 120)` - the candidate got the full budget even though the baseline had already spent 120 s of it. | The candidate's timeout is the budget minus the baseline's duration (`engine.py:825-831`). `test_candidate_timeout_is_reduced_by_the_baseline_cost` PASS. |
| 9 | The comparison uses the collected test map | The run kept only the *failing* ids and a count, so a test the candidate skipped or dropped was either invisible or read as "newly passing" (a baseline failure that vanished looked like an improvement). | Both runs record `{test id -> outcome}` (`engine.py:227-229`, `engine.py:289-306`); `dropped` (`engine.py:980`), `silenced` (`engine.py:983-987`) and `vanished` (`engine.py:988`) are named in the report and fail the gate (`engine.py:1039`), and a vanished test is no longer counted as newly passing (`engine.py:991`). `tests/unit/test_collected_test_ids.py` - 6 tests PASS. |
| 10 | The scanner rescan runs inside the sandbox seam scope | Observed assertion: `assert [] == [<executor>]` - the rescan ran the operator's scanner binary outside any scope, so a container runtime was not applied to it. | Every scanner run goes through `_run_scanner` (`engine.py:1093-1104`), which opens `scanner_seam_scope(self.executor)` (`engine.py:69`, `engine.py:1100`). `test_the_scanner_rescan_runs_inside_the_sandbox_seam_scope` PASS. |
| 11 | A suite that does not collect its own tests is inconclusive | Observed assertion: `assert 'tests/test_calc.py' in 'The baseline suite could not be established: the baseline suite executed no test...'` - a conftest that silences a module made the baseline prove nothing, and the check said nothing about the file. | The tests a file *defines* are computed from the AST (`engine.py:328-375`) and compared with the ids the run collected (`engine.py:379-387`); a file that defines 3 tests and contributes 1 is named in the reason, and the check is `inconclusive` (`engine.py:890`, `engine.py:1052`). `tests/unit/test_silenced_suite.py` - 8 tests PASS. |

---

## 7. Known Limits

1. **The baseline is computed per base commit.** The comparison is always made
   against the recorded base commit, and the baseline of one (repository, base
   commit) pair is measured once per run (`engine.py:408`, `engine.py:1489-1499`).
   A test that is flaky *between* the two runs - failing in the baseline and
   passing in the candidate - is reported as "newly passing"
   (`engine.py:991`), and the gate does not retry: the report records the
   attempts, and the first failure is never suppressed
   (`RepoFixOS.md` §9.3, lines 493-494). A genuinely flaky test therefore
   remains a pre-existing failure, not a candidate regression.
2. **A conftest that silences a test in *both* runs is caught only when the
   static inventory can see the test.** The collected-id rule closes the
   candidate side - a test the base commit collected and the candidate drops,
   or collects but skips, is a named regression (`engine.py:980-988`) - and the
   static inventory closes the base side: the tests a file *defines* are
   computed from the AST (`engine.py:328-375`) and compared with the ids the
   run collected, so a suite that silences a third of itself is
   `inconclusive` (`engine.py:890`). What remains open is the case the
   inventory cannot see: a test that is *generated at runtime* (a
   `pytest_generate_tests` hook, a test factory) is not a statically defined
   test, so a conftest that silences exactly those stays invisible to both
   the comparison and the inventory.
3. **A test that neither run collects and no file defines is invisible to
   both sides.** The comparison only sees what pytest reported, and the
   inventory only sees what the files define; the collection rules are pinned
   by the judging argv (`-o python_files=test_*.py *_test.py`,
   `engine.py:673`) so a patch cannot narrow them, but the repository's own
   layout decides which files exist at all.
4. **A slow baseline eats the candidate's budget.** The candidate's timeout is
   the remaining wall-clock budget (`engine.py:825-831`), floored at one
   second; a suite that legitimately needs the whole budget after a slow
   baseline can be cut short, and the run is then reported as timed out
   (`engine.py:932-943`) - a `failed` verdict for a timing reason.
5. **The sandbox seam needs the scanner's tools inside the image.** The
   verification rescan now runs inside `scanner_seam_scope`
   (`engine.py:1093-1104`), so a container runtime routes the operator's
   scanner binary into the sandbox instead of the host, and the scope is
   context-local: a scan that follows the verification in the same process is
   back on the host path. What is still open is the image itself - it does
   not carry the operator's scanner binaries
   (`src/autofix_os/sandbox/executor.py:9-14`), so a sandboxed rescan of a
   repository whose tools are missing from the image has to report that
   honestly instead of quietly running the tool on the host.

---

## 8. Overall Suite Validation Result

- **Targeted files:**
  `python -m pytest tests/unit/test_collected_test_ids.py tests/unit/test_baseline_comparison.py tests/unit/test_verification_integrity.py tests/unit/test_silenced_suite.py tests/integration/test_verification_engine.py -q`
  -> **45 passed**, exit code `0` (35 unit + 10 integration).
- **Full repository suite** (run by the lead over the whole checkout):
  **664 passed, 13 skipped**.
- **No new dependencies, no commits.** The implementation change this report
  covers is confined to `src/autofix_os/verification/engine.py` and
  `tests/unit/test_verification_integrity.py`.
- **Two fixtures in the supporting file were adapted** (both are explained in
  the change report, neither weakens an assertion):
  `tests/unit/test_verification_integrity.py` (the `_PytestRecorder` fixture) now
  writes the
  JUnit report a real pytest run leaves behind - without it the engine cannot
  classify the per-test outcomes, so the check is inconclusive instead of
  `passed`; and
  `tests/unit/test_verification_integrity.py::test_diff_policy_allows_protected_edits_when_the_operator_opts_out`
  now edits an operator-configured path (`repofix.toml`) instead of a file in
  the always-protected core, and additionally asserts that the same edit is
  rejected without the opt-out.
