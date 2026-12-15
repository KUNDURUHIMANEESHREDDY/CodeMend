# CodeMend engineering status

## 2026-12-15 — main state

Current `origin/main`: `7d9e1e4` plus the commit adding this status (JS/TS
experimental scanner adapters). Repository: public
`KUNDURUHIMANEESHREDDY/CodeMend`, default branch `main`, single worktree at
`C:\Users\himan\Downloads\CodeMend-main`. Duplicate sub-projects are archived
at `C:\Users\himan\Downloads\CodeMend-archive-20261215\` (manifest inside).

### Shipped and verified on `main`

- **Consolidation (P0.1).** Remote history squashed to `b9d5492`; duplicates
  archived out of the tree; canonical tree is top-level `src/`, `tests/`,
  `docs/`, `.github/`, `alembic/`, `benchmarks/`, `pyproject.toml`.
- **`[review]` config and review Action.** `.autofix.toml` `[review]` section
  is narrowing-only for repository policy, operator-only `auto_submit`, unknown
  keys rejected. Composite action `.github/actions/codemend-review/action.yml`;
  `.github/workflows/pr-review.yml` uses trusted `main` only and publishes
  comments only when repository variable `CODEMEND_ENABLE_PR_COMMENTS=true`.
  Repository Actions policy allows `pull_request_target` only for that workflow.
- **Live review proof.** Smoke PR #68 (closed, unmerged, run `49602633359`):
  `github-actions[bot]` posted one batched walkthrough review with inline
  finding and created the `codemend/review` check run (`neutral`).
- **Deterministic review rules.** 13 rules in `github/pr_review.py`: Python
  AST-verified rules (eval, exec, shell execution, pickle/dill/marshal, unsafe
  yaml.load, disabled TLS verify, tempfile.mktemp, mutable defaults) and narrow
  JS/TS direct-sink heuristics. SARIF derives rule metadata from the same
  registry. Severity filtering, `block_on`, and compact walkthrough supported.
- **Stale finding resolution (`7d9e1e4`).** On a new PR head, inline comments
  whose finding no longer appears are edited with a `**Resolved**` note while
  keeping the fingerprint marker; never resolved for files without a reviewable
  patch or findings hidden only by `severity_floor`/`max_comments`.
- **Release pipeline.** `.github/workflows/release.yml` (tag-gated build,
  `SOURCE_DATE_EPOCH`, distribution contract + clean install/uninstall, SBOM,
  build provenance, PyPI OIDC trusted publish behind protected `pypi`
  environment). `pypi` environment created with required reviewer
  `KUNDURUHIMANEESHREDDY` and deployment policy restricted to `v*` tags.
- **`v0.1.0` tag pushed at `7d9b5e2`** (run `49667832957`): build job all steps
  success. Publish job failed with PyPI `invalid-publisher` — no PyPI trusted
  publisher was registered; nothing was published.
- **Experimental JS/TS scanners (this commit).** `eslint` (fixed built-in rule
  set, `--no-config-lookup`, JavaScript only) and `tsc` (`tsconfig.json`
  required, parses `--pretty false` diagnostics) registered as experimental
  adapters, not in the validated matrix. Real-tool tests
  (`tests/integration/test_js_scanners_real.py`) skip when binaries are absent;
  exercised locally on 2026-12-15 with eslint 9.39.5 and tsc 5.9.3 (all 3
  passed).

### Local gates

- On `7d9e1e4` (stale-resolution change): `ruff check src tests` clean,
  `mypy` strict 0 issues in 134 files, `pytest -q tests/unit` 1085 passed /
  17 skipped.
- On the JS/TS adapter change (2026-12-15, Windows, Python 3.11.9):
  `ruff check src tests` clean, `mypy` strict 0 issues in 136 files, full
  `pytest -q` **1159 passed, 76 skipped, 0 failed** in 560.57 s (skips are
  POSIX/symlink/optional-binary/live-credential gates, not silent passes).

### Verified remote gates

- CI `49606052554` and Security `49606052636` on `7d9b5e2`: both success.
- CI/Security on `7d9e1e4` and the JS/TS adapter commit: pending at time of
  writing.
- Release run `49667832957` on `v0.1.0`: build success, publish failed
  (`invalid-publisher`).

### Open / blocked

- **PyPI publish:** blocked on one-time trusted/pending publisher registration
  on PyPI (project `codemend`, owner `KUNDURUHIMANEESHREDDY`, repo `CodeMend`,
  workflow `release.yml`, environment `pypi`). After registering, re-run
  `gh run rerun 49667832957 --failed` and approve the `pypi` deployment.
- **P0.5 remaining:** stale-resolution is unit-tested but has not been proven
  live on a disposable PR with two commits; concurrent duplicate delivery is
  not hardened. Check-run creation is skipped when no new findings and no
  stale comments exist.
- **P0.3 multi-language:** JS/TS adapters are experimental only. Validated
  matrix remains Python-only. The sandbox image
  (`docker/sandbox-image/Dockerfile`) does not carry Node tools, and the Docker
  daemon is not running on this host, so the image (and its digest anchored in
  `scanner-versions.toml`) cannot be rebuilt here.
- **P0.4 real LLM repair benchmark:** not started — no live provider
  credentials and no labeled 30-task corpus.
- **P0.2 security:** High findings from the 2026-12-05 boundary audit are fixed
  with regression tests; Medium findings and dispositions remain in
  `docs/security/p02-boundary-audit-2026-12-05.md`.
- **Environment gaps:** Docker daemon unavailable on this host; KALDRAX not
  installed; POSIX-only tests skip on Windows (they run in Linux CI); no live
  model provider configured.

### Next

1. Register the PyPI publisher and re-run the failed `v0.1.0` publish job, or
   leave the tag unpublished as decided.
2. Prove stale resolution live on a disposable PR with a second commit.
3. When Docker is available: add pinned Node + eslint/tsc to the sandbox image,
   update the image digest anchor, then promote the adapters into the validated
   matrix with CI version parity.
4. Build the P0.4 labeled repair corpus and run real-provider acceptance.

---

## Historical snapshot (2026-12-05) — superseded by the section above

Integration of the 16 snapshot PRs, lockfile re-audits, P0.2 High-finding fixes
(host cleanup, artifact confinement, container cleanup, pip cwd, JUnit parsing,
redaction) and the test-defect fixes are recorded in git history and in
`docs/security/p02-boundary-audit-2026-12-05.md`. Facts from that snapshot
(integration worktree paths, stale baseline SHA, PR list) no longer describe
the repository and must not be used as current baseline.
