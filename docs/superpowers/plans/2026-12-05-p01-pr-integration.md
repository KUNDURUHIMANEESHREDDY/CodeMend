# P0.1 PR integration and green-main implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) or superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Account for all 16 open PRs, integrate their work onto `origin/main` in dependency order without losing changes, and restore a verifiably green integrated branch on Windows with honest PASS/BLOCKED reporting.

**Architecture:** Work only in the isolated `wt-p01` worktree on `integration/p01-20261205`. Integrate stacked tips rather than replaying every commit: #37 subsumes #35, #58 subsumes #39–#57, #64 subsumes #63. After each merge, run the PR's own targeted tests plus ruff and mypy; fix semantically, never by taking one side blindly. Publication and live-model claims stay blocked without authorization/credentials.

**Tech Stack:** Python 3.11, Typer, SQLite, pytest, ruff, mypy, Docker, GitHub Actions, hash-pinned `lockfile`/`lockfile.dev`.

**Spec:** `AGENTS.md` sections 4 (P0.1) and 7.

## Global Constraints

- Never rewrite, reset or delete the two pre-existing worktrees or their untracked/committed work.
- No pushes, merges to `origin`, PR comments, or spending without explicit authorization.
- No ignored CVEs, no disabled checks, no weakened tests.
- Preserve hash verification in both lockfiles; every version bump must have PyPI-verified SHA-256 hashes.
- Missing Docker/model credentials are BLOCKED, never PASS.
- `#66` must land before any branch that edits `lockfile`/`lockfile.dev`.

## Review Focus

- A merge that silently drops a security guard from the workspace stack (path denylist, no-follow dirfd, atomic-write symlink defense).
- A conflict resolution that resurrects pre-rebrand paths or removes the `codemend` command/aliases.
- `#39` hunks that are already superseded by main being re-applied and regressing behavior.
- `.github/workflows/ci.yml` aggregate `required` job duplication after merging #34/#31/#35/#37.
- Windows-only failures being mistaken for product failures (and vice versa) when the same tests pass on Linux CI.

---

### Task 0: Baseline, instructions, CVE remediation

**Files:**
- Modify: `AGENTS.md`, `docs/engineering-status.md`, `lockfile`, `lockfile.dev`
- Test: OSV batch audit; `tests/integration/test_github_publish*.py`

- [x] Merge the engineering brief into `AGENTS.md` without dropping existing conventions.
- [x] Create clean worktree `wt-p01` from `origin/main`.
- [x] Cherry-pick #66 (`bb243f9`); verify 1.45.2 hashes against PyPI and OSV.
- [x] Bump `lockfile.dev` OpenTelemetry to 1.45.2 and certifi to 2026.10.18 (`f686406`, `5484130`).
- [x] Verify both locks: 0 OSV vulnerabilities.
- [x] Record status and PR ledger in `docs/engineering-status.md`.

### Task 1: Integrate #33 (live lanes split)

**Files:** `.github/workflows/live-lanes.yml`, docs/tests touched by the branch.

- [ ] `git merge --no-ff origin/fix/split-live-lanes-and-provider-fallback-20261027`
- [ ] Resolve conflicts semantically; keep the live GitHub contract lane blocking.
- [ ] Verify workflow YAML parses and `gh workflow view` recognizes jobs.
- [ ] Commit; record disposition.

### Task 2: Integrate #34 (pin workflow actions)

**Files:** `.github/workflows/*.yml`

- [ ] Merge #34, resolving `ci.yml`/`live-lanes.yml` drift.
- [ ] Confirm every `uses:` is a 40-char SHA (no floating tags).
- [ ] Verify only one aggregate `required` job exists.
- [ ] Commit.

### Task 3: Integrate #35 → #37 (packaging + loopback hardening)

**Files:** `pyproject.toml`, `README.md`, `docker-compose.yml`, `.github/workflows/ci.yml`, packaging tests.

- [ ] Merge the **#37 tip** (subsumes #35).
- [ ] Keep legacy web stack out of the default CLI install; preserve the lock guard.
- [ ] Run `tests/unit/test_packaging_contract.py` and the compose/loopback security tests.
- [ ] Commit.

### Task 4: Integrate #39 → #58 (workspace security stack)

**Files:** `src/autofix_os/api/workspace_routes.py`, `repository/git_adapter.py`, `cli/commands.py`, `llm/opencode.py`, workspace tests, `ci.yml`, `security.yml`, lockfiles.

- [ ] Merge the **#58 tip** (subsumes #39–#57).
- [ ] Strip #39 hunks already present on main (`report_command_error`, `) from None`, `[REDACTED]`, `setuptools>=84.1.0`); keep only the unique `run_workspace_git_action` adapter and `certifi` bump.
- [ ] Verify no `lockfile`/`lockfile.dev` regression against Task 0 (re-run OSV audit).
- [ ] Run `tests/integration/test_workspace_api.py`, `tests/unit/test_workspace_*.py`, `tests/unit/test_sandbox_prove_cli.py`.
- [ ] Add/confirm path-traversal, symlink, reparse-point and secret-denylist regressions.
- [ ] Commit.

### Task 5: Integrate #31 (OpenCode lifecycle/cost)

**Files:** `src/autofix_os/llm/opencode.py`, `tests/unit/test_opencode_process_tree.py`, `ci.yml`, docs.

- [ ] Merge #31; drop hunks already on main (`DEFAULT_MAX_OUTPUT_BYTES`, `OutputBudget`).
- [ ] Verify process-tree termination on Windows and POSIX paths.
- [ ] Run the OpenCode unit tests.
- [ ] Commit.

### Task 6: Integrate #63 → #64 (PR review + behavior replay)

**Files:** review services, GitHub inline-comment code, Docker behavior replay, `README.md`, `pyproject.toml`.

- [ ] Merge the **#64 tip** (subsumes #63); resolve the duplicated README section.
- [ ] Verify review code is dry-run/least-privilege by default and cannot auto-merge or post without authorization.
- [ ] Run review/behavior-replay tests; container tests are BLOCKED if the image is unavailable.
- [ ] Commit.

### Task 7: Integrate #59 (OpenCode provider docs)

- [ ] Merge #59; ensure the new table row/section does not duplicate main's existing prose.
- [ ] Commit.

### Task 8: Full verification and ledger

- [ ] `ruff check src tests` → 0 issues.
- [ ] `mypy` → 0 issues.
- [ ] `python -m pytest -q` → record exact pass/fail/skip; every failure must be understood.
- [ ] Locked install (`--require-hashes`) and wheel build/install.
- [ ] OSV audit both locks → 0 vulnerabilities.
- [ ] Update `docs/engineering-status.md` with all 16 dispositions and exact evidence.
- [ ] Report skills used, commits, divergences, blockers, next action.

## Rollback

Every merge is a commit on `integration/p01-20261205` only. A bad merge is reverted with `git revert -m 1 <merge>` or by resetting the integration branch to the last verified commit; pre-existing worktrees are never touched.
