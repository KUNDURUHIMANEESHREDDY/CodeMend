# PR reviewer verification and holdout results

Date: 2026-11-26
Branch: feat/pr-review-evidence-20261126 (draft PR #63)
Status: local evidence only; not production ready, no automatic model comments.

## Verification boundary

A model may suggest a changed Python line and related caller location, but
neither its words nor its citations are sufficient to establish a defect.
The independent, execution-free Python AST verifier currently recognizes:

- A simple, unconditional change from a literal string return to an
  incompatible literal type, where an unchanged direct caller invokes
  a string-only method on that return value.
- A change introducing required positional arguments to a function, where
  an unchanged direct caller supplies too few arguments.

The verifier checks an exact-SHA PR-head source copy and a clean, exact-base
checkout; the selected locations must be part of the actual PR added-line
patch and a resolved KALDRAX caller dependency. Only direct imports of
top-level undecorated Python functions and unshadowed names are eligible.
All other model proposals are rejected as **not independently verified**.
Static evidence is not proof of runtime behavior. No external project code
is executed by the verifier or the holdout benchmark.

## Public, unseen repository structural benchmark

Read-only shallow checkouts, inspected at these commits:

| Source repository | Commit | KALDRAX files | Dependencies | Sampled seeded regressions | Detected | False positives against unchanged code |
|---|---|---:|---:|---:|---:|---:|
| pallets/itsdangerous | 672971d66a2ef9f85151e53283113f33d642dabd | 18 | 69 | 4 | 4 | 0 |
| pallets/click | 08b803cf32ceb2ae6a772c62d5da42757a897d44 | 103 | 331 | 4 | 4 | 0 |
| pallets/markupsafe | 4e111271b1494995708a9e878a10829b5e10c7ba | 17 | 16 | 0 | — | — |

The benchmark script selects real Python import/caller pairs via KALDRAX,
injects hypothetical missing-required-argument changes **in memory** with
the Python AST, and checks whether the independent verifier detects them.
It also checks that unchanged source does not generate those findings.
No source files in the cloned public repositories were changed or executed.

Across the 8 sampled positive and 8 sampled unchanged-negative cases, the
observed verifier detection and rejection rates were both 8/8.
**Do not call this general precision/recall:** cases are selected only when
they match the supported AST pattern. MarkupSafe had no qualifying sample.
There are no real historical defect labels, and model recall on unfamiliar
PRs was not evaluated.

Reproduce from a trusted AutoFix OS development checkout with KALDRAX
installed or on PYTHONPATH (no network request made by this script):

~~~powershell
python scripts/benchmark_pr_review_holdouts.py PATH_TO_ITSDANGEROUS PATH_TO_CLICK PATH_TO_MARKUPSAFE --limit 4
~~~

## Local model acceptance (synthetic code only)

A controlled synthetic PR changed a Python function return from a string
literal to a dictionary literal while an existing caller still used
the string-only upper() method. The code was original synthetic fixture
text, not a private project or public repository submitted to a model.
Ollama inference remained on localhost.

- qwen2.5:3b-instruct: on one acceptance run, selected the changed line
  and the real dependent call site. The independent static verifier
  confirmed the narrow return-contract mismatch and generated a
  replacement explanation from AST evidence. No comment posted.
- lfm3:1.7b: failed structured-output validation with MalformedResponseError;
  no result admitted or posted.
- Earlier small-model probes showed malformed output, unrelated call-site
  anchors and reversed explanations. Those failed closed; they are not
  counted as correct detections.

**No general model accuracy score is claimed.** No live GitHub PR review
has been shown to independently identify a genuine previously unknown bug.

## Release blockers

- GitHub Actions runner provisioning, tracked in issue #17: hosted CI/Security
  jobs failed before their test/scanner steps ran.
- Model findings remain preview-only, regardless of --publish.
- Hosted CI, unfamiliar PR model scoring, runtime reproduction, and integration
  against broader languages and real repository conditions remain unverified.
- False-negative coverage is intentionally extensive outside the limited
  Python AST patterns, and a positive result may still need human review.


## False-positive regression hardening (2026-11-26 update)

Additional unit tests exposed a previously unverified failure mode:
a new required-argument finding could be emitted for a caller that was
**already invalid** against the old function signature. A similar risk
existed when an import was shadowed by a second import or local definition.

The independent verifier now requires that a candidate direct call was
accepted by the old, undecorated function's supported positional signature
(its minimum and maximum positional-argument counts). It also rejects
competing imports, local function/class declarations and other detected
bindings that shadow the target symbol. For literal return changes,
the original no-argument call must have been valid before the PR.

This is a conservative false-positive reduction; it does not establish
general Python name resolution or runtime equivalence. The verifier still
declines decorated functions, dynamically resolved calls, overloaded
types and other unsupported patterns.

The earlier eight seeded holdout examples intentionally exercised
well-formed old calls, so this hardening is measured mainly by explicit
negative regression tests, not by a new unbiased real-defect benchmark.
