# Real historical pull-request benchmark — v1

Date: 2026-11-26
Branch: feat/pr-review-evidence-20261126 (draft PR #63)
Manifest: [historical_prs_v1.json](../benchmarks/historical_prs_v1.json)
Results: [historical_prs_qwen_result.json](../benchmarks/historical_prs_qwen_result.json)

## Historical issue-family labels

These are real, merged public GitHub PRs, not synthetic bug injections.
"Introduced" means independent public evidence links the historical change
to a named regression. "Mitigated" means a corrective PR addressed that
issue family; it is NOT a claim that the entire corrective PR is bug-free.

| Historical PR | Narrow label | Evidence |
|---|---|---|
| [Click #2796](https://github.com/pallets/click/pull/2796) | Introduced Click/Typer make_metavar context incompatibility | [Typer discussion #1215](https://github.com/fastapi/typer/discussions/1215) |
| [Requests #6667](https://github.com/psf/requests/pull/6667) | Introduced shared SSLContext caching compatibility problems | [Requests issue #6730](https://github.com/psf/requests/issues/6730) and [revert #6767](https://github.com/psf/requests/pull/6767) |
| [Typer #1225](https://github.com/fastapi/typer/pull/1225) | Mitigated by pinning Click below 8.2 | PR statement and Typer discussion #1215 |
| [Typer #1222](https://github.com/fastapi/typer/pull/1222) | Mitigated Click 8.2 compatibility issues | PR and [Typer release notes](https://github.com/fastapi/typer/blob/master/docs/release-notes.md) |
| [Requests #6767](https://github.com/psf/requests/pull/6767) | Mitigated SSLContext caching problems by reverting the feature | PR explicitly reverses #6667 |

Each case pins an exact base and head SHA. The evaluator verified the
merged PR metadata and confirmed a relevant path appeared in the actual
PR patch. Historical applications were not executed to reproduce their
reported bugs. Labels are report- and maintainer-grounded, not separately
reproduced by this benchmark.

## Verified results

Mode: AutoFix OS KALDRAX cross-file reviewer on isolated clean base
checkouts. A local Ollama model qwen2.5:3b-instruct was selected, but
the reviewer did not reach inference in any case. Historical evaluation
was explicitly opt-in for closed merged PRs. Normal PR review still
requires open PRs.

| Case | Review result | Model invoked |
|---|---|---|
| Click #2796 | insufficient_cross_file_evidence | No |
| Requests #6667 | insufficient_cross_file_evidence | No |
| Typer #1225 | insufficient_cross_file_evidence | No |
| Typer #1222 | context_budget_exceeded | No |
| Requests #6767 | insufficient_cross_file_evidence | No |

- Documented introduced regressions detected: **0 / 2**.
- Introduced regressions missed/unsupported: **2 / 2**.
- Mitigation controls evaluable: **0 / 3**.
- Independently verified issue-family findings: **0**.
- Actual local model inference calls: **0 / 5**.
- General precision, recall and false-positive rate: **undefined**.
- Comments published: **0**.

This reflects the end-to-end reviewer's current coverage gap. It is
not evidence that the model is good or bad on these PRs because no
inference was reached. Do not confuse this with the separate, seeded
synthetic Python AST verifier holdout results.

## Reproduce

Use a trusted AutoFix OS checkout with KALDRAX installed or added to
Python's import path and GitHub CLI authenticated. The script checks
public PR metadata, and optionally fetches public exact-base Git
snapshots into an isolated directory. It does not run or install
the historical repositories' code, nor does it mutate GitHub PRs.

~~~powershell
$env:PYTHONPATH = "C:\path\to\kaldrax\src;src"
python scripts/benchmark_historical_prs.py
python scripts/benchmark_historical_prs.py --workspace "$env:TEMP\autofix-historical-pr-bases" --fetch-public-bases --local-ollama-model qwen2.5:3b-instruct --output benchmarks/historical_prs_qwen_result.json
~~~

Append --case click-2796-metavar-introduced to select one case.
Provider errors, context limits, and missing evidence are reported
separately and are never treated as clean reviews.

## Priorities before a CodeRabbit-equivalent claim

1. Version-aware cross-repository dependency context, including external
   callers such as Typer depending on Click.
2. Independent, governed behavioral reproduction checks for stateful
   bugs such as SSLContext caching and concurrency.
3. Ranked evidence retrieval and bounded chunking for larger PRs.
4. More independently labeled real PR regressions, adjudicated issue
   matches and separate accuracy, coverage, cost and latency metrics.
5. Restore GitHub Actions runner allocation, tracked in issue #17,
   and obtain passing hosted CI and Security before merging.

Earlier synthetic-only results are documented in
[pr_review_benchmarks_20261126.md](pr_review_benchmarks_20261126.md).
