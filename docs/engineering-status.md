# CodeMend engineering status

## 2026-12-15 — consolidation, review packaging, release pipeline

- Review Action proved live on smoke PR #68 (run `49602633359`): `pr-review.yml` initially failed with `startup_failure` because `pull_request_target` was blocked by repository Actions policy (no jobs/logs). Added a repository Actions policy allowing `pull_request_target` only for `.github/workflows/pr-review.yml`; re-triggered run completed, posted one batched review and inline comment from `github-actions[bot]`, and created `codemend/review` check run (conclusion `neutral`). Set repository variable `CODEMEND_ENABLE_PR_COMMENTS=true`. PR #68 closed without merging.
- Broadened deterministic review rules in `src/autofix_os/github/pr_review.py`: Python AST rules for `exec`, pickle/dill/marshal, unsafe `yaml.load`, disabled TLS verification, `tempfile.mktemp`, mutable defaults, `os.system`/`os.popen`/`create_subprocess_shell`, plus import-alias resolution; JS/TS direct-sink rules for `new Function`, shell-capable `child_process`, TLS verification opt-out, and HTML sinks. Rule registry now carries severities; SARIF derives metadata from the same registry. Docs/CHANGELOG refreshed; pending commit/push/CI.

- `origin/main` history was squashed to `b9d5492`; all sub-projects were tracked inside one repo.
- Branch `chore/archive-duplicate-projects` (commits `6231b64`, `9e3d07c`, `15c6b3c`, `e7a9a62`, pushed to `origin`) removes the duplicate sub-projects from the tree. They are archived at `C:\Users\himan\Downloads\CodeMend-archive-20261215\` with a manifest; nothing there was deleted.
- Canonical codebase is the top-level `src/autofix_os` package and `tests/`.
- Added `[review]` configuration section (`enabled`, `max_comments`, `severity_floor`, `block_on`, `walkthrough`, operator-only `auto_submit`), wired into `codemend review` (local and GitHub paths). Repository `.autofix.toml` can only narrow `enabled`, `max_comments`, `severity_floor`, `block_on`.
- Added composite action `.github/actions/codemend-review/action.yml`; `.github/workflows/pr-review.yml` now uses it (trusted `main` checkout only, publication still gated on `CODEMEND_ENABLE_PR_COMMENTS`).
- Release packaging: added `scripts/verify_distribution.py` (artifact contract + clean-venv install/uninstall smoke, stdlib-only), `.github/workflows/release.yml` (tag-gated build, SBOM, build provenance, PyPI OIDC trusted publishing behind the `pypi` environment), `docs/release.md`, and contract tests.
- Local gates on `e7a9a62` + packaging changes: `ruff check src tests` clean, `mypy` strict 0 issues in 134 files, `pytest -q tests/unit` 1067 passed / 17 skipped (POSIX/symlink skips), workflow action pins clean; local `python -m build` + `scripts/verify_distribution.py --smoke-install` passed.
- Remote CI/Security on `e7a9a62`: CI run `49593638620` success (all 6 OS/Python gates, locked install, required); Security run `49593646221` success (gitleaks full-history with 28 added duplicate-history exact fingerprints in `.gitleaksignore`, dependency audit, SBOM, release gate).
- Open: packaging changes uncommitted/unpushed at time of writing; branch not yet merged to `main` (no PR opened). Pending Phase 2 items: GitHub App (optional), docs for self-host, benchmark corpus.

---

Last updated: 2026-12-05
Owner: current agent session (P0.1)

## Baseline and working state

| Item | Value |
| --- | --- |
| Public `origin/main` | `bfc6f8a5d8e3b66a8dae59b1606d7da9e96094ce` (2026-11-30) |
| Integration branch | `integration/p01-20261205` (local only; not pushed) |
| Integration worktree | `C:\Users\himan\Downloads\CodeMend-main\wt-p01` |
| Base relationship | `origin/main` is an ancestor of the integration branch (all work is re-applied on the verified public base) |
| Python | 3.11.9 |
| Docker | client/server 29.10.1 available |
| `ruff check src tests` | 0 issues |
| `mypy` (strict) | 0 issues in 131 source files |
| `lockfile` (runtime) | 30 pins, 0 OSV vulnerabilities |
| `lockfile.dev` | 51 pins, 0 OSV vulnerabilities |
| GitHub CLI | authenticated as `KUNDURUHIMANEESHREDDY` (read-only use; nothing pushed) |

### Checkout map (important)

The workspace root `C:\Users\himan\Downloads\CodeMend-main` is a wrapper, not a repository. The real git dir is `CodeMend-main\.git`; it hosts two pre-existing linked worktrees plus the integration worktree:

- `CodeMend-main` — branch `master`, HEAD `9367fbd`, parent `65d6893 "initial commit"`. Re-initialized with **no merge-base with `origin/main`**; not directly mergeable. Preserved untouched (committed CRLF publication fix, fixture-LF changes, agent docs, and uncommitted `BlobRestorer` work).
- `CodeMend-integration` — detached at `bfc6f8a` (= `origin/main`) with 3 uncommitted CRLF-related files (`patcher.py`, `git_adapter.py`, `verification/engine.py`). Preserved untouched.
- `wt-p01` — clean integration worktree created from `origin/main`; no pre-existing local edits were touched.

`.agent-teams/codemend-test-fix/` is prior team state and is treated as read-only evidence. No user edits, commits or untracked files in the two pre-existing worktrees were reverted, deleted or rewritten.

## Completed this session

### 1. Instructions merged

The full engineering/acceptance brief was merged into `AGENTS.md` without dropping the pre-existing repository conventions (issue tracker in `.scratch/`, triage labels, domain docs). Added a local checkout map and the rule that `GLOSSARY.md` / `docs/adr/` are currently absent and must not be silently retired.

### 2. Security failures root-caused and fixed

Default-branch Security runs `46476245239` and `46418034397` failed deterministically in **“Audit the locked runtime set”**:

```text
Found 1 known vulnerability in 1 package
Name              Version ID              Fix Versions
opentelemetry-api 1.45.1  CVE-2026-126360 1.45.2
```

The `release gate` job then failed only because `DEPENDENCY_AUDIT_RESULT=failure` (cascade, not a separate defect).

- PR #66 is exactly the lockfile bump and its own Security run `46930447139` is green. It was cherry-picked cleanly as `bb243f9`.
- Independent OSV check: `opentelemetry-api==1.45.1` → `GHSA-mf5v-w3w3-f6cg`; `1.45.2` → no vulns. PyPI artifact hashes match the lock.
- **Additional hidden defect found:** `lockfile.dev` still pinned the vulnerable `opentelemetry-api==1.45.1` (the dev lock is not audited by CI) and `certifi==2026.7.22` (`GHSA-6q48-6c7w-9gw2` / `CVE-2026-144304`). Both were bumped with PyPI-verified hashes (`f686406`, `5484130`), then `certifi` advanced to `2026.10.23` when the workspace stack was integrated.

### 3. All 16 snapshot PRs integrated

Every open PR is accounted for. Eight tips were merged directly; the remaining eight are proven supersets by commit ancestry (`git merge-base --is-ancestor`).

| # | Title (short) | Head | Disposition |
| --- | --- | --- | --- |
| 66 | OpenTelemetry CVE lockfix | `1baccc5` | **Integrated** (`bb243f9`), extended to the dev lock |
| 64 | isolated behavior replay | `30fd922` | **Integrated** (`3c0b60a`); subsumes #63 |
| 63 | conservative inline PR review | `1fcd9a7` | **Superseded** by #64 (ancestry verified) |
| 59 | OpenCode provider docs | `a3b9d34` | **Integrated** (`c913345`) |
| 58 | workspace credential-store exclusion | `85c2fda` | **Integrated** (`252d92a`); subsumes #39, #42, #43, #44, #56, #57 |
| 57 | workspace secret-file denylist | `cae12ac` | **Superseded** by #58 |
| 56 | workspace no-follow dirfd | `b79d74f` | **Superseded** by #58 |
| 44 | directory-fsync API contract test | `4fafcb9` | **Superseded** by #58 |
| 43 | fsync parent dir after atomic replace | `58d262c` | **Superseded** by #58 |
| 42 | atomic-write symlink redirection | `91ca2c8` | **Superseded** by #58 |
| 39 | CLI errors + Git process boundary | `75bb898` | **Superseded** by #58 (adapter + certifi are present) |
| 37 | loopback services + lock guard | `eb1e54a` | **Integrated** (`13dbd39`); subsumes #35 |
| 35 | optional legacy web extra | `62ba6df` | **Superseded** by #37 (ancestry verified) |
| 34 | pin workflow actions to SHAs | `31f2788` | **Integrated** (`764b209`) |
| 33 | split live lanes / provider fallback | `adc5889` | **Integrated** (`8791f9a`) |
| 31 | OpenCode lifecycle/cost | `45861a9` | **Integrated** (`34552a4`) |

Notable semantic conflict resolutions (never a blind side-pick):

- `ci.yml`: kept one fail-closed aggregate `required` job (least-privilege `contents: read`), merged the action-pin check and the Compose/lock guard steps.
- `setuptools`: adopted `>=84.1.0` in `build-system` and both CI installs (security patch from the workspace stack).
- `pyproject.toml`: kept both the `legacy-web` extra and the new opt-in `review` extra.
- `workspace_routes.py`: adopted the hardened `run_workspace_git_action` seam, descriptor-relative no-follow file APIs, and secret denylist; removed the superseded path-based helper.
- Redaction: aligned auto-merged tests to main's single shared `[REDACTED]` marker.
- `pr-review.yml`: pinned both actions and made comment posting **opt-in** behind `vars.CODEMEND_ENABLE_PR_COMMENTS` (preview by default), per the “no publication without authorization” rule.

### 4. Lockfiles regenerated and re-audited

- Runtime `lockfile` was regenerated with the repo's documented toolchain (`uv pip compile pyproject.toml --python-version 3.11 --generate-hashes`), constrained to the existing pins, then the legacy web stack (FastAPI/Uvicorn/Starlette/httptools/watchfiles/websockets) was removed. `pip install --dry-run --require-hashes -r lockfile` resolves; the CI “reject stale web dependencies” guard passes.
- `lockfile.dev` gained the `wheel` build tool (required by the host-side prefetch test, previously an undeclared implicit dependency) and `certifi 2026.10.23`.
- Both locks audit clean through the OSV batch API (no ignored advisories).

### 5. Test defects found and fixed (root cause, not symptom)

| Failure | Root cause | Fix |
| --- | --- | --- |
| `test_derived_image_real.py` (2) | Tests anchored to the *manifest* digest while the host image is locally rebuilt; one asserted the wrong digest | Anchor to the running host image digest; pass it explicitly (`9430ffd`) |
| `test_prefetch_judges_offline.py` | `pip wheel --no-build-isolation` needs host `wheel`, which was undeclared | Declare `wheel>=0.43` in the `dev` extra + `lockfile.dev` (`4fdaa61`) |
| `test_provider_contract_strict.py` (4) | #31 replaced `subprocess.run` with `_run_bounded`, but fakes still patched `subprocess.run` | Retarget fakes to `_run_bounded` 4-tuples (`cabdc42`) |
| subprocess allowlist (1) | #64 added two host exec sites | Allowlisted after review: read-only git verify and Docker-only pinned probe (`cabdc42`) |
| `workspace_routes` mypy (11) | POSIX-only `os.O_*` symbols and untyped capability sets fail strict typing on Windows | Portable `getattr` constants + typed sets (`5bd73cd`) |
| `opencode` mypy/ruff | POSIX-only `os.killpg`/`SIGKILL`; try/except/pass | Portable lookups + `contextlib.suppress` (`5324e9f`) |

One reported failure (`test_pr_review_workflow`) was a mid-run artifact: the test module was imported before an in-flight workflow edit; it passes on re-run and in the clean full suite.

### 6. Packaging and install evidence

| Check | Result |
| --- | --- |
| `python -m build --wheel` | `codemend-0.1.0-py3-none-any.whl` built |
| Clean-venv wheel install | success; `codemend`, `autofix`, `repofix` all return `CodeMend version 0.1.0` |
| Legacy web in default install | absent (`fastapi`/`uvicorn` not importable); present only under `legacy-web`/`dev` extras |
| Locked install (`--require-hashes -r lockfile` + `pip install --no-deps -e .`) | success; `codemend version` and `--help` exit 0 |
| `docker compose config --quiet` (with `.env.example`) | exit 0 |

### 7. Full verification (Windows, this worktree)

| Check | Result |
| --- | --- |
| `ruff check src tests` | 0 issues |
| `mypy` strict | 0 issues / 131 files |
| OSV audit | `lockfile` 30 pins, 0 vulnerable; `lockfile.dev` 51 pins, 0 vulnerable |
| Clean full `pytest -q` | **1114 passed, 39 skipped, 0 failed** in 595.93 s |
| First full run (before the 6 fixes) | 6 failed, 1108 passed, 39 skipped (all 6 since fixed) |

The 39 skips are environmental/opt-in, not silent passes: 13 require real Phase-2 scanner binaries, 9 require POSIX `dir_fd`/`fsync`, 2 require POSIX process-group kill, 2 need the optional `kaldrax` module, 2 need the `bandit` binary, 2 need the `detect-secrets` binary, and the live-provider/live-PR tests require explicit env flags and credentials.

### 8. P0.2 security-boundary audit (in progress)

Four independent read-only audits (host processes, Docker, secrets, filesystem/state) were consolidated into `docs/security/p02-boundary-audit-2026-12-05.md`. All four High findings found by the audits are fixed with regression tests:

| High finding | Fix | Commit |
| --- | --- | --- |
| Host cleanup could delete outside the worktree via C-quoted `git status` | `git status -z`, lexical validation, `lstat`-based deletion | `d1c37f7` |
| Restored-DB `Artifact.path` used unconfined for read/export/delete/copy | `confine_to_root` in registry, lifecycle and backup | `6ee02dc`, `72ed027` |
| Docker timeout left the container running with the worktree mounted | Named containers + `docker rm -f` on timeout/cancel | `d9c3221` |
| Host resolver ran `python -m pip` with the repository as cwd | Neutral cwd + `-P` | `2e6e699` |

Also fixed: candidate-influenceable JUnit XML parsing (bounded, no-follow, no DTD/entities) and redaction of JSON-quoted keys (`089c2d7`).

Local scanner evidence: `bandit` 5 medium (1 real, now fixed; 4 triaged false positives/acceptable), `detect-secrets` false positives only, `pip-audit` clean on both locks and the environment, real Docker escape suite 17 passed. The P0.2 gate is **not** yet met: Medium findings (image pinning at run time, mount allowlist, resource-limit wiring, scan host fallback, output buffering, unredacted diff display, raw stderr in errors, file permissions, bare executable resolution, ruff target validation) remain open with dispositions recorded in the audit document.

## Blocked / environment gaps

- **Live lanes:** no listener on `localhost:20128` and no valid `sk-or-v1-…` credential. BLOCKED, not PASS/FAIL. The live GitHub contract lane passes independently.
- **Sandbox image digest / `codemend doctor`:** the committed `scanner-versions.toml` anchors `sha256:8c0810…`, while the local daemon holds a freshly rebuilt image (`sha256:7d277e…`). Docker-backed integration tests pass by anchoring to the running image, but `doctor` correctly fails closed on the mismatch. BLOCKED pending either pulling the anchored image or deliberately re-anchoring. Follow-up (P0.2): stop the container tests from overwriting the shared `DEFAULT_IMAGE` tag so a test run cannot invalidate the manifest for later commands.
- **`pip-audit`:** not installed locally; `uv 0.13.13` is now available. Dependency audit used the OSV batch API against both hash-pinned locks. Release validation still needs the pinned `pip-audit` path.
- **POSIX-only security checks:** the workspace no-follow/dir_fd and process-group tests skip on Windows; they must pass on the Linux CI lane before release.
- **Publication / real-model acceptance:** not authorized in this session; no pushes, merges to `origin`, PR comments or cloud code sharing were performed.

## Next actions (P0.1 close-out → P0.2)

1. Push the integration branch only with explicit authorization; verify the remote SHA and let CI run the Linux matrix, locked install, security and live lanes on the integrated head.
2. Re-anchor or pull the sandbox image so `codemend doctor` and the default derived-image path are green; isolate the container tests' image tag.
3. Run the Phase-2 real scanner matrix with `bandit`, `pip-audit` and `detect-secrets` installed from the `phase2` extra.
4. Proceed to P0.2 security-boundary audit (subprocess callers, Docker mounts, egress, state/artifact storage, publication tokens).
5. Keep publication and live-model claims blocked until credentials, environment and authorization exist.
