# CodeMend engineering status

Last updated: 2026-12-05
Owner: current agent session (P0.1)

## Baseline and working state

| Item | Value |
| --- | --- |
| Public `origin/main` | `bfc6f8a5d8e3b66a8dae59b1606d7da9e96094ce` (2026-11-30) |
| Integration branch | `integration/p01-20261205` |
| Integration worktree | `C:\Users\himan\Downloads\CodeMend-main\wt-p01` |
| Integration commits on top of `origin/main` | `bb243f9` (#66), `f686406` (dev-lock OpenTelemetry), `5484130` (dev-lock certifi) |
| Python | 3.11.9 |
| Docker | client/server 29.10.1 available |
| `ruff` | 0 issues on `src tests` |
| `mypy` (strict) | 0 issues in 125 source files |
| GitHub CLI | authenticated as `KUNDURUHIMANEESHREDDY` (repo, workflow scopes) |

### Checkout map (important)

The workspace root `C:\Users\himan\Downloads\CodeMend-main` is a wrapper, not a repository. The real git dir is `CodeMend-main\.git`; it hosts two pre-existing linked worktrees plus the new integration worktree:

- `CodeMend-main` — branch `master`, HEAD `9367fbd`, parent `65d6893 "initial commit"`. This branch was re-initialized and has **no merge-base with `origin/main`**; it is not directly mergeable. It carries 13 files / 168 insertions relative to `origin/main` (a committed CRLF publication fix, 8 test-fixture LF changes, and agent docs) plus uncommitted work.
- `CodeMend-integration` — detached at `bfc6f8a` (= `origin/main`) with 3 uncommitted CRLF-related files (`patcher.py`, `git_adapter.py`, `verification/engine.py`).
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
- Independent OSV check: `opentelemetry-api==1.45.1` → `GHSA-mf5v-w3w3-f6cg` (quadratic-time `traceparent` parsing); `1.45.2` → no vulns.
- PyPI artifact hashes for `1.45.2` match the lockfile exactly (`2cbd73…a34` wheel, `d7b000…6b4` sdist).
- **Additional hidden defect found:** `lockfile.dev` still pinned `opentelemetry-api==1.45.1`, and the dev lock is not audited by CI. It also pinned `certifi==2026.7.22`, vulnerable to `GHSA-6q48-6c7w-9gw2` / `CVE-2026-144304` (bundled compromised emSign intermediate CA keys; fixed `2026.10.18`). Both were bumped with PyPI-verified hashes (`f686406`, `5484130`).
- Post-fix OSV batch audit: **`lockfile`: 39 pins, 0 vulnerable; `lockfile.dev`: 50 pins, 0 vulnerable.**

### 3. Live-lanes failure classified

Run `46493817410` is **BLOCKED, not a code failure**:

- Live GitHub contract lane passed (17/17).
- “Preflight - LLM router” failed because nothing listens on `http://localhost:20128/v1`.
- Direct OpenRouter fallback refused because the configured credential is not an `sk-or-v1-…` key.
- The real provider test was skipped.
- Prior live runs have also never been green on main. This lane measures runner/router availability, not product correctness. It cannot be fixed by a code change; it needs a reachable router/model endpoint and a valid credential.

### 4. Test baseline on the integrated branch (Windows)

| Check | Result |
| --- | --- |
| `tests/integration/test_github_publish.py` + `test_github_publish_local_push.py` | **15 passed** (55.86 s) on pristine `origin/main` + #66 |
| `ruff check src tests` | pass |
| `mypy` (strict) | pass, 125 files |
| Full `pytest -q` | see “Current run” below |

## Local unpushed work — disposition

| Cluster | Location | Finding | Decision |
| --- | --- | --- | --- |
| Committed CRLF publication fix `9367fbd` (`publish.py`, 25/9) | `CodeMend-main` master | Restores every tracked file via `git show`; encodes bytes as UTF-8 (binary-unsafe). No merge-base with `origin/main`. | Preserve; do **not** cherry-pick as-is. Re-derive only if a failing test reproduces on a clean base. |
| Uncommitted `BlobRestorer` + `run_bytes` (188+/24−) | `CodeMend-main` worktree | Byte-safe but no path-traversal validation, no added/renamed/symlink/mode handling; restore runs before diff-policy check. | Preserve as candidate; harden + TDD before any adoption. |
| `.gitattributes` injection + `--ignore-space-change` (14+/11−) | `CodeMend-integration` worktree | Writes/stages `.gitattributes` into the user worktree and hides it via an engine hack; weakens patch-context integrity. | Reject as-is; keep only as documented fallback for disposable verification worktrees. |
| 8 test-fixture LF hardening files | `CodeMend-main` master | Real, independent test robustness work. | Candidate for re-application onto the integration branch. |
| `docs/agents/*`, `AGENTS.md` | `CodeMend-main` master | Agent documentation. | Superseded by the merged `AGENTS.md`; keep docs/agents files. |
| `reports/debug_*.py`, `pytest_*.log`, `prs.json`, CI logs | both worktrees | Debug/evidence debris. | Do not commit; preserve as investigation evidence. |
| `reports/repro_f1_minimal.py` | `CodeMend-main` untracked | Real security repro (test-rewrite lets a broken patch reach `verified`). | Preserve and convert to a regression test in P0.2/P0.4. |

**Decision on the CRLF fixes:** the publish integration suite passes 15/15 on a clean `origin/main` worktree on Windows. The prior 8 failures were specific to the re-initialized `CodeMend-main` worktree/state, not reproducible on the verified base. Per the “failing test first” rule, no speculative CRLF change is being merged until a deterministic regression reproduces on the clean base.

## Open PR ledger (16)

Refreshed 2026-12-05; details in `reports/` and the PR integration analysis.

| # | Title (short) | Head | Draft | Mergeable | Disposition |
| --- | --- | --- | --- | --- | --- |
| 66 | OpenTelemetry CVE lockfix | `1baccc5` | yes | MERGEABLE | **Integrated locally** (`bb243f9`), extended to dev lock |
| 64 | isolated behavior replay | `30fd922` | yes | MERGEABLE | pending |
| 63 | conservative inline PR review | `1fcd9a7` | yes | MERGEABLE | pending |
| 59 | OpenCode provider docs | `a3b9d34` | no | MERGEABLE | pending |
| 58 | workspace credential-store exclusion | `85c2fda` | yes | MERGEABLE | pending |
| 57 | workspace secret-file denylist | `cae12ac` | yes | MERGEABLE | pending |
| 56 | workspace no-follow dirfd | `b79d74f` | no | MERGEABLE | pending |
| 44 | directory-fsync API contract test | `4fafcb9` | no | MERGEABLE | pending |
| 43 | fsync parent dir after atomic replace | `58d262c` | no | MERGEABLE | pending |
| 42 | atomic-write symlink redirection | `91ca2c8` | no | MERGEABLE | pending |
| 39 | CLI errors + Git process boundary | `75bb898` | no | CONFLICTING | pending |
| 37 | loopback services + lock guard | `eb1e54a` | yes | MERGEABLE | pending |
| 35 | optional legacy web extra | `62ba6df` | yes | CONFLICTING | pending |
| 34 | pin workflow actions to SHAs | `31f2788` | yes | CONFLICTING | pending |
| 33 | split live lanes / provider fallback | `adc5889` | yes | MERGEABLE | pending |
| 31 | OpenCode lifecycle/cost | `45861a9` | yes | CONFLICTING | pending |

## Blocked / environment gaps

- **Live lanes:** no listener on `localhost:20128` and no valid OpenRouter-format key. BLOCKED, not PASS/FAIL.
- **pip-audit / uv:** not installed locally; dependency audit was performed with a stdlib OSV batch query against both hash-pinned lockfiles. Release validation still needs the pinned `pip-audit` path.
- **GitHub publication / real model acceptance:** not authorized in this session; no pushes, merges, PR comments or cloud code sharing were performed.
- **Docker container proofs:** daemon available (29.10.1) but the sandbox image/prove suite has not yet been re-run in this session.

## Next actions (P0.1)

1. Land the dependency-ordered security/workspace stack after the PR overlap analysis; resolve conflicts semantically.
2. Re-apply the independent fixture-LF test hardening onto the integration branch.
3. Run the full suite, wheel build/install, locked install and the authorized container/live checks; record exact counts.
4. Reconcile every one of the 16 PRs as merged / equivalent / superseded / explicitly deferred with evidence.
5. Keep publication and live-model claims blocked until credentials and authorization exist.
