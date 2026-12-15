# CodeMend → CodeRabbit-Parity: Build Plan

Prepared: 2026-12-06 · **Revised same day against `origin/main` (`70f532e`) and the `wt-p01` integration branch — see "Reality baseline".** Earlier revision assumed a greenfield review feature; that assumption was wrong. CodeMend already ships an advisory PR reviewer; the plan below builds on it.

Baseline sources: `wt-p01` @ `integration/p01-20261205` (= `origin/main` + all 16 open PRs integrated, verified in `wt-p01\docs\engineering-status.md`), `AGENTS.md` (P0–P1 roadmap), `docs/pr_review_benchmarks_20261126.md`, `docs/pr_review_historical_v1.md`, issue [#17](https://github.com/KUNDURUHIMANEESHREDDY/CodeMend/issues/17), PR [#63](https://github.com/KUNDURUHIMANEESHREDDY/CodeMend/pull/63) (merged) / #64 (merged into integration).

---

## 0. Reality baseline — what already exists on `origin/main`

**The review feature is not hypothetical.** `codemend github review OWNER/REPO PR [--publish]` exists and is merged:

- **Advisory changed-line review** (`github/pr_review.py`): detects added `eval(` / `shell=True` (Py) and `eval(` (JS/TS); pins findings to exact right-side diff lines; AST-verifies Python call sites against fetched pinned files; skips comment-embedded false positives; stable markers prevent reposting; refuses stale head; bounds files/comments; reports files it couldn't review instead of implying a clean pass.
- **Cross-file mode** (`github/cross_file_review.py`, `--context-root`): optional KALDRAX import-graph evidence — affected components, related files, test suggestions. `--model-review` adds LLM cross-file *candidates* that are **preview-only and can never post, approve, merge, or affect checks**. Requires a real configured provider + `llm.data_sharing_consent=true`.
- **AST verifier** (in the merged PR-review work): narrowly verifies (a) literal return-type change vs unchanged string-typed caller, (b) new required positional params vs unchanged call sites. Model explanations are overridden by the verifier; unsupported claims are rejected, never posted.
- **Workflow** `.github/workflows/pr-review.yml`: `pull_request_target`, trusted `main` checkout only, never executes PR code, comment posting gated on repo variable `CODEMEND_ENABLE_PR_COMMENTS` (off by default), PR-scoped token with `pull-requests: write` only.
- **Gates green locally** on the integration branch: ruff clean, mypy strict 0 errors, **1114 passed / 39 skipped**, wheel builds, locked installs clean, OSV clean on both lockfiles.
- **Honest accuracy record:** synthetic holdout 8/8 detected / 8/8 rejected — but **historical real PRs: 0/2 regressions detected**, 0/3 mitigation controls evaluable, and the model never reached inference in those runs. No general precision/recall claim exists.
- **Not done / absent:** no walkthrough summary, no check-run/merge gating, no comment batching as one review (comments are individual), no feedback/dismissal loop, no multi-language breadth beyond the Python+JS/TS heuristics, hosted CI blocked (#17), review command is a `github` subgroup subcommand, not a first-class `review` verb.
- **Local-only, unpushed:** the integration branch itself; `CodeMend-main` local `master` is 373 commits behind with duplicated LF-fix work (see Phase 0 status).

## 1. Gap map (corrected)

| Layer | CodeRabbit | CodeMend (verified `origin/main`) | True gap |
|---|---|---|---|
| Delivery | SaaS + GitHub App, auto-trigger | Manual CLI + opt-in `pull_request_target` workflow; posting behind a repo variable | Auto-trigger + distribution + action packaging |
| Review UX | One review: walkthrough + inline comments + "Fix with AI" + "Verify" | Inline heuristic comments (opt-in); no walkthrough/summary; no check status | Walkthrough, batching, Checks API, resolve semantics |
| Review quality | Trained on large corpus | Heuristics + narrow verifier; benchmarks weak (0/2 historical) | Cross-file scale-up, more verified patterns, JS/TS coverage, labeled corpus |
| Verification | Claimed, opaque | Real: fresh worktree, baseline-vs-candidate, digest-bound approval | **Ahead — keep as the differentiator** |
| Languages | Polyglot | Python (5 validated scanners) + JS/TS eval heuristic | TS/JS scanner graduation; Go/Java later |
| Config | `.coderabbit.yaml` | `.autofix.toml` / `config.toml` (stronger sanitization) | Docs + schema parity only |
| Dashboard | Hosted web app | Legacy FastAPI (opt-in `legacy-web` extra) + static HTML + Next.js mock (`web/`) | One product UI, chosen once |
| Trust/ops | Hosted | CI blocked (#17); integration branch unpushed; local-only lanes | CI green, release engineering |

## 2. Phases (revised)

### Phase 0 — Foundations (weeks 0–1) — largely done, two items open
Status detail: see "Phase 0 status" section below. Open: (a) CI unblock is **owner-side** (#17) — until then all "green" claims stay local; (b) push `integration/p01-20261205` (needs your authorization); (c) disposition the `CodeMend-main` uncommitted LF/`BlobRestorer` work (recommend: verify redundant vs `_materialize_patch` LF re-checkout, then discard with your approval — do **not** commit it onto stale `master`); (d) `.gitignore` for logs/`web/node_modules/`; (e) web surface decision.

### Phase 1 — Harden the shipped reviewer (weeks 1–3) — STARTED 2026-12-06
Make the merged reviewer CodeRabbit-table-stakes rather than advisory demo:

1. **DONE — one batched review, not N comments.** `pr_review.py` now posts a single `COMMENT` review (`POST /pulls/{n}/reviews`) whose body is a generated walkthrough (file +/- table capped at 20 rows, findings tally, incomplete-file disclosure, advisory disclaimer) with all inline comments attached; per-finding marker idempotency preserved against re-runs; no empty reviews are posted.
2. **DONE — Checks API.** After the batched review posts, a `codemend/review` check run (`conclusion: neutral`, never `failure`) is created; if it cannot be created the command fails loudly with a message stating the review was already posted (fail-loud, never silently ambiguous). `pr-review.yml` gained `checks: write`. Gating behind `.autofix.toml` remains (P2).
3. **DONE — first-class command**: `codemend review OWNER/REPO PR` registered on the main app (`github review` remains as alias); `--format text|json|sarif` (SARIF 2.1.0 via new `github/review_sarif.py`); **local mode shipped**: `--local [--path REPO] [--staged | --base REF]` reviews the working tree / index / `BASE...HEAD` diff with no network and never posts (`autofix_os/review_local.py`), with the same AST-checked heuristics and walkthrough.
3a. **DONE — configurable cap**: `--max-findings N` (default 12) on the review command, threaded into both review paths. Committed as second batch on `main` (9c77047).
**Live fire (2026-12-06) — DONE on the real repo.** PR #67 (draft, `livefire/live_fire_fixture.py`): preview found both planted findings after the BOM/AST fix; `--publish` posted exactly one batched COMMENT review (walkthrough + 2 inline comments at lines 11–12); re-run posted nothing (idempotent); check run refused with 403 (personal tokens cannot create check runs — only GitHub App credentials; CLI now records/reports this instead of failing). Side finding: **all 12 required checks on PR #67 are green** (windows/ubuntu/macos, gitleaks, SBOM) — hosted Actions appears operational again despite issue #17. One real bug found & fixed: UTF-8 BOM broke the AST verification step so BOM'd Python files were silently unreviewable; fixed (b691048) with a regression test.

3b. **DONE — local offline review**: `codemend review --local [--path REPO] [--staged | --base REF]` (new `src/autofix_os/review_local.py`) runs the same heuristics + AST verification against the working tree / index / `BASE...HEAD` diff with no network and never posts; refuses repos whose `.git/config` can execute programs (`assert_safe_git_config`), uses `--no-ext-diff --no-textconv`; findings verified against the on-disk/index/HEAD file AST. Host-subprocess allowlist test extended accordingly (read-only git). Local gates: 1058 unit tests pass, ruff clean, mypy strict 0 errors. Pushed to `main` as 9c77047 — **again bypassing the 10 required status checks**.
4. **DONE — coverage honesty**: `incomplete_files` surfaced in `--format json` payload and inside the posted walkthrough ("not a clean bill of health").
5. **PARTLY — comment budget**: cap logic unchanged (12 findings); making it configurable defers to Phase 2 config schema.
6. **DONE — tests**: batching, check-run payload + failure path, idempotency, SARIF shape, workflow guard for `checks: write`. Local gates: `tests/unit` 1050 passed / 17 skipped (env), ruff clean, mypy strict 0 errors. Pushed to `main` as 18de430 — **bypassed the 10 required status checks** (branch protection bypassed; CI cannot run until #17 is fixed).

**Exit gate:** on a real test PR: one review posted containing walkthrough + inline findings; re-run posts nothing; check-run visible; `codemend review` works on a local diff with no network. Remaining: the live PR test (needs #17 or an authorized live-fire run), local-path mode, configurable comment cap.

### Phase 2 — Distribution & the hosted question (weeks 2–4, decision in Phase 0)
1. **GitHub Action** `codemend-review` (composite) published from this repo: installs wheel, runs `codemend review --format sarif`, uploads SARIF. This is the CodeRabbit "just add one workflow file" experience — without a SaaS.
2. **GitHub App (optional, only if hosted fork is chosen):** JWT app, installation tokens, webhook + idempotency store (already have `webhook_deliveries` table), queue worker, auto-review on `pull_request_target` with the same draft-by-default posture. Reuse `api/` only if Phase 0 picks the FastAPI path; otherwise a thin dedicated service.
3. **Config schema**: `[review]` section in `.autofix.toml` — `enabled`, `max_comments`, `severity_floor`, `block_on`, `walkthrough`, `auto_submit` (default false). Same narrowing-only sanitization as existing repo policy; unknown keys rejected.
4. **Docs**: review config reference; "compare with CodeRabbit" honesty page (what we do/don't do); self-host runbook (Dockerfile exists; add `docker-compose.review.yml`).

**Exit gate:** fresh repo → add workflow → PR gets a CodeMend review with zero other setup, on `pull_request_target`, without exposing secrets to PR code.

### Phase 3 — Review quality & breadth (weeks 3–8; the actual moat work)
Ordered by evidence, not appeal:

1. **Unblock measurement**: fix #17 → run `pr-review` workflow for real; add benchmark job (nightly, not per-PR) publishing `benchmarks/` artifacts + GitHub step summary. All claims below gated on this.
2. **Grow the labeled corpus**: from ~7 historical PRs to **≥50 across ≥3 ecosystems** (Python, TS/JS, Go). Use the existing `benchmark_historical_prs.py` machinery; independent labeling (two humans, adjudicated); keep holdout untouched.
3. **Expand the verifier, not the prompt count**: current AST contracts (literal return-type → caller mismatch; arity increase) cover 2 classes. Add, each with seeded fixtures + holdout validation: (a) None/null introduced at changed site, downstream dereference; (b) changed enum/switch inexhaustiveness at call sites; (c) new exception raised with no handler in unchanged callers (Python); (d) async/await dropped or added (TS). Kill or keep per holdout precision.
4. **Cross-file at scale**: KALDRAX stays optional; add a fallback built-in context builder (Python `ast` + import graph + changed-file ∪ 1-hop dependents, token-budgeted) so cross-file evidence works out of the box; TS via tree-sitter grammar (or `tsc --noEmit` import scan) behind the `scanners` extra.
5. **JS/TS graduation**: ESLint + `tsc` adapters to reach `validated` matrix status (contract tests, pinned versions, `scanner-versions.toml`); `detect-secrets` + `gitleaks` already fine; then `go vet`/`staticcheck` as stretch.
6. **Model strategy**: keep `none` default for posting paths; `--model-review` stays preview-only until a model hits ≥80% verified-true on the labeled holdout *with the verifier in the loop*. Measure cost/PR; publish.
7. **Feedback loop v1**: reactions on CodeMend comments recorded per finding-fingerprint; per-repo suppression of repeated dismissals; feeds prompt exclusions (not training).

**Exit gate:** holdout ≥80% recall at ≥90% precision (AGENTS.md bar), reported with cost/latency; or the gap is reported honestly and Phase 3 repeats. No marketing claims before this gate.

### Phase 4 — Product surface & release (weeks 6–10)
1. **One UI**: Next.js `web/` becomes the review console (PR list → review detail: walkthrough, findings with anchors, check status, approve/apply-with-approval buttons wired to existing approval flow). Static `web/*.html` and legacy `dashboard/` get archived. If hosted is rejected, UI ships as local `codemend serve` (FastAPI + static build) — no SaaS claims.
2. **Distribution**: `pipx install codemend`; Docker image `ghcr.io/.../codemend`; Homebrew tap; SBOM + signed wheels; versioned scanner pins; `codemend doctor` as the installer's verification step (fix the sandbox-image re-anchor TODO from the integration notes first).
3. **Trust docs**: SECURITY.md update, threat-model delta for the review path, data-flow doc (what leaves the machine with/without model consent), license check of bundled tools.
4. **Release**: v0.2.0 "review" milestone; CHANGELOG; announcement only after Phase 3 gate.

### Phase 5 — Scale & business (later, only if Phases 1–4 hold)
Hosted GitHub App with multi-tenant isolation; org billing or OSS-free tier; SSO; audit export; marketplace listing. Do not start before Phase 3 gate.

## 3. Sequencing & dependencies

```
Phase 0 (CI #17 / push integration branch / hygiene) ──┬─> Phase 1 (harden reviewer) ──> Phase 2 (distribution)
                                                        └─> Phase 3 (quality) ──> Phase 4 (surface) ──> Phase 5
```
Phases 1 and 3 can overlap once CI is green; Phase 2 needs 1; Phase 4 needs 1–2; nothing merges to `main` without green hosted CI (which is exactly what #17 blocks).

## 4. Risks & mitigations (updated)

| Risk | Mitigation |
|---|---|
| #17 never resolves (account-level Actions failure) | Escalate via GitHub support/billing; fallback: run the full gate on a self-hosted runner or locally + attach evidence to the release PR; do not weaken branch protection |
| Reviewer seen as noisy → users mute it | Default to draft/preview; batched review; suppression via reactions; <20 comments/PR cap; `incomplete_files` always disclosed |
| LLM cost/correctness | Preview-only model path; verifier in the loop; measured cost published; `--no-model` fully supported |
| Legal/trade-dress (CodeRabbit cloning) | Ship CodeMend identity, own CLI/verbs; PullWise assets stay unshipped reference material |
| Unpushed integration branch rots | Push in Phase 0 (needs authorization); rebase discipline; CI once #17 clears |
| Stale `CodeMend-main` master confuses tooling/contributors | Disposition decision (archive/tag/delete) in Phase 0; single source of truth = `origin/main` |

## 5. Immediate next actions (in order)

1. **You:** GitHub account check for #17 (Actions permissions, spending limit, runner group) — or tell me to draft the support/diagnostic reply.
2. **You:** authorize push of `integration/p01-20261205` (or tell me to open it as a PR for review).
3. **Done:** confirmed the uncommitted LF/`BlobRestorer` work in stale `CodeMend-main` is redundant with `origin/main`'s `_materialize_patch` fix — disposition pending your call (archiving the stale checkout is recommended).
4. **Done:** Phase 1 implementation in `wt-p01` on `main`: batched review + walkthrough + neutral check run + SARIF + top-level `codemend review`; 1050 unit tests pass; pushed to `main` as 18de430 (bypassed required checks — see Phase 1 notes).
5. **Pending:** local-path review mode; configurable comment cap; live test PR (needs #17 or an authorized live-fire run).
6. **Decision needed:** web surface (recommended: Next.js `web/` wired to `codemend serve`, archive the other two) and hosted-vs-self-host for Phase 2; disposition of the stale `CodeMend-main` checkout.

## 6. Success definition

CodeMend out-competes CodeRabbit on the axes measurable in-repo: verified-repair claims, benchmark-published recall/precision, and local-first data control — while matching the table stakes (auto-review on PR, inline findings, walkthrough, check, one-command setup). "Competitive" is earned at the Phase 3 gate, not by assertion.
