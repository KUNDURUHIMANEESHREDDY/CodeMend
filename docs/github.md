# GitHub integration and publication

`codemend github ...` layers GitHub operations on top of the local analysis
engine. Local analysis never depends on GitHub access, and nothing in this
module reads, copies, or prints a token: authentication belongs entirely to the
`gh` CLI (`gh auth login`), and Git push credentials come from the ambient Git
credential configuration that `gh auth login` installs.

```
codemend github auth status
codemend github repos
codemend github scan OWNER/REPO [--ref REF] [--mode report|propose|autofix]
codemend github publish RUN_ID [--draft-pr]
```

## `github publish` (implemented)

`github publish` performs a real publication:

1. **Gates** (section 11.2) are evaluated first, as pure in-memory/DB checks.
2. **Durable idempotency** is consulted; a retried publication returns the
   recorded pull request and starts no subprocess at all.
3. The verified patch is **materialized in an isolated clone** that CodeMend
   owns (under `storage.worktrees_dir`, default `<data_dir>/worktrees`).
4. Only the dedicated `autofix/...` branch is **pushed, without force**.
5. A **draft pull request** is created with `gh pr create`, using explicit
   `--head`/`--base` and a body that carries the verification matrix and its
   limits.

It never merges, never deploys, and never pushes to the default branch.

### Publication gates

Every check below runs **before** the first subprocess is created. A rejection
therefore produces zero git/gh side effects.

| Gate | Failure type | Exit code |
|---|---|---|
| `github.enabled = true` | `PolicyViolationError` | 3 |
| `github.use_gh_cli = true` (only the `gh` path is implemented) | `AutoFixError` | 2 |
| Repository is in `github.allowed_repositories` (when that list is non-empty) | `PolicyViolationError` | 3 |
| Repair attempt status is exactly `verified` | `VerificationFailureError` | 5 |
| A verified `PatchArtifact` with a readable diff exists | `VerificationFailureError` | 5 |
| Base SHA is an exact 40-character commit id | `VerificationFailureError` | 5 |
| Patch artifact / attempt base SHA matches the run base SHA (not stale) | `VerificationFailureError` | 5 |
| Changed-file count within `resources.max_changed_files_per_repair` | `PolicyViolationError` | 3 |
| Destination is a dedicated `autofix/...` branch, never the default branch | `PolicyViolationError` | 3 |
| No critical/high finding is marked resolved without a verified attempt | `VerificationFailureError` | 5 |

### Execution failures

| Condition | Error | Exit code |
|---|---|---|
| `gh`/`git` missing, authentication failure, 401/403, rate limit, unreachable remote | `AuthenticationError` | 7 |
| Base SHA missing from the repository, patch no longer applies, remote branch diverged | `VerificationFailureError` | 5 |
| A push/PR command timed out | `OperationCancelledError` | 6 |

### Idempotency

Two layers, both deterministic:

* **Durable** — a row in `idempotency_keys` (scope `github_publish`, key =
  SHA-256 of `repository-id | base-sha | head-branch | base-branch`, payload =
  `{url, number, commit}`) short-circuits a retry before any subprocess runs.
* **Remote** — before creating a PR, `gh pr list --head <branch> --base <base>
  --state open` is consulted; an already-open PR for the same head/base is
  returned rather than duplicated.

The durable key deliberately excludes the draft flag, so a retry with a
different `--draft-pr` value still returns the existing PR instead of opening a
second one.

### Safety properties enforced in code

* **No shell strings.** Every command is an argument vector with an explicit
  `cwd` and timeout; `shell=True` is never used.
* **Minimal child environment.** A fixed allowlist is copied into child
  processes (`PATH`, `SystemRoot`, `GH_CONFIG_DIR`, `APPDATA`, Git config
  locations, ...) plus forced non-interactive/prompt-free overrides
  (`GIT_TERMINAL_PROMPT=0`, `GH_PROMPT_DISABLED=1`, `NO_COLOR=1`). Token-bearing
  variables (`GH_TOKEN`, `GITHUB_TOKEN`, ...) are never propagated.
* **The user's worktree is untouched.** The patch is applied in a fresh clone
  created under AutoFix's own directory; the user's branch list and files are
  not modified.
* **No force push.** The refspec is built without a leading `+`, `--force` is
  never passed, and the branch must start with `autofix/`.
* **No push into the source tree.** If the configured remote URL resolves back
  to the local working repository, publication is refused.
* **Escaped, redacted output.** PR title/body, error messages, and returned
  strings pass through secret redaction and ANSI/control-character stripping;
  HTML-significant characters are entity-escaped in the body.
* **No hooks.** The publication commit uses `--no-verify`.

### Pull-request body

The body is deterministic (so an idempotent retry rebuilds byte-identical
output) and contains: concise summary, run/attempt ids, linked finding ids,
base branch + base SHA, head branch, patch commit, patch artifact checksum,
changed-file list, verification matrix, checks not run, residual risk, and the
explicit statement that **passing checks does not prove the repository is
bug-free**. Auto-merge and auto-deploy are stated as disabled.

### Configuration

```toml
[github]
enabled = true                 # master switch for publication
use_gh_cli = true              # only the authenticated gh path is implemented
default_draft_pr = true        # draft unless the caller opts out
allowed_repositories = []      # empty = any repository; otherwise an allowlist of OWNER/REPO
```

### Returned payload

`--json` returns a superset of the original keys:

```json
{
  "status": "published",
  "branch": "autofix/fix-1a2b3c4d",
  "base_branch": "main",
  "draft": true,
  "title": "CodeMend: verified repair for ...",
  "body": "## CodeMend verified repair ...",
  "base_sha": "0123456789abcdef0123456789abcdef01234567",
  "commit_sha": "...",
  "changed_files": ["app.py"],
  "checks": [{"check_type": "syntax", "status": "passed", "required": true, "command": "...", "exit_code": 0}],
  "checks_not_run": ["regression_test", "unit_tests", "integration_build"],
  "pushed": true,
  "existing": false,
  "repository": "acme/demo",
  "pr_url": "https://github.com/acme/demo/pull/17",
  "pr_number": 17
}
```

`status` is `published` for a newly created pull request and `existing` when
the same head/base was already published or already open.

## Advisory PR review (`codemend review`)

`codemend review OWNER/REPO PR_NUMBER` (alias: `codemend github review ...`) posts an advisory, changed-line review of an open pull request. It never checks out, builds, installs or executes PR code; GitHub patches and pinned-SHA file contents are parsed read-only.

Behaviour contract:

- **Preview by default.** Without `--publish` nothing is written to GitHub. With `--publish`, exactly **one** batched `COMMENT` review is posted: the body is a walkthrough (changed-file table, heuristic finding tally, coverage disclosure, advisory disclaimer) and the inline comments anchor to exact right-side lines with markers `<!-- repofix-review:v1:... -->` so re-runs skip findings already posted. On a new head, inline comments whose finding no longer appears in the fresh review are edited to add a `**Resolved**` note (never resolved when the file lacked a reviewable patch or the finding was filtered only by `severity_floor`/`max_comments`), and the resolution is counted in `resolved`.
- **Check run.** Publishing also tries to create a `codemend/review` check run. By default its conclusion is `neutral`; setting `[review].block_on` to a severity (`low`/`medium`/`high`/`critical`) makes it `failure` when a reported finding meets that floor. GitHub only allows App credentials to create check runs, so `gh` personal tokens get a clean "not created" note on an otherwise successful publish; the Actions workflow (`GITHUB_TOKEN` + `checks: write`) can create it. A refused check run never blocks or partially fails the already-posted review — the outcome is reported as `check_run_posted`/`check_run_error`.
- **Opt-in in CI.** `.github/workflows/pr-review.yml` stays preview-only unless the repository variable `CODEMEND_ENABLE_PR_COMMENTS=true` is set. The workflow runs on `pull_request_target` from the trusted `main` checkout only, invoking the composite action `.github/actions/codemend-review/action.yml` (inputs: `repository`, `pr-number`, `publish`, `max-findings`, `format`, `github-token`; output: `report`). The action never checks out or executes PR code.
- **Coverage is disclosed.** Files without a reviewable patch (binary, too large, oversized source) are reported as `incomplete_files`; a run with gaps never reads as a clean pass.
- **Formats.** `--format text` (default), `json` (machine-readable report) or `sarif` (SARIF 2.1.0 for code-scanning surfaces). `--json` forces JSON. `--max-findings N` caps reported findings (default from `[review].max_comments`, initially 12).
- **Configuration (`[review]`).** Both local and GitHub modes read `[review]` from the operator config and from the repository's trusted `.autofix.toml`: `enabled` (default `true`), `max_comments` (12), `severity_floor` (`low`), `block_on` (`never`), `walkthrough` (`true`), and operator-only `auto_submit` (`false`, publish without `--publish`). A repository policy may only narrow these: disable review, lower `max_comments`, raise `severity_floor`, or make `block_on` stricter; it can never set `auto_submit` or hide the walkthrough. Findings carry a severity (`low`/`medium`/`high`/`critical`): `low` for mutable defaults and HTML sinks, `medium` for code execution, shell, TLS and temp-file heuristics, and `high` for pickle/dill/marshal and unsafe YAML loaders.
- **Local mode.** `codemend review --local [--path REPO] [--staged | --base REF] [--max-findings N]` runs the same heuristics against the working tree, the staged index, or `BASE...HEAD` — no network, nothing posted. Untracked files are not reviewed (`git diff HEAD` only covers tracked changes); use `--staged` for a pre-commit review. New untracked files therefore never appear; stage them first.
- **Not a security audit.** Deterministic findings are potential issues requiring human confirmation. Python rules cover `eval`, `exec`, shell execution (`subprocess` with `shell=True`, `os.system`, `os.popen`, `asyncio.create_subprocess_shell`), `pickle`/`dill`/`marshal` deserialization, `yaml.load` without a safe loader, disabled TLS verification, `tempfile.mktemp`, and mutable defaults; they are cross-checked against the AST of the pinned head file, and mismatched patch/source aborts the review. JavaScript/TypeScript rules are narrow direct-sink heuristics: direct `eval`, `new Function`, shell-capable `child_process` calls, disabled TLS verification, and `innerHTML`/`outerHTML`/`document.write` sinks. Optional KALDRAX context and `--model-review` findings remain preview-only and are never auto-posted.

## Testing

`tests/unit/test_github_publish.py`,
`tests/integration/test_github_publish.py` and
`tests/integration/test_github_publish_local_push.py` are offline and
deterministic:

* the integration suite creates a real Git repository with a **local bare
  `origin`** (`file://` URL) and a **fake `gh`** (`gh.cmd` -> Python) placed
  first on `PATH`; real `git` runs, so assertions read real remote refs;
* the publication's **real push path** runs against that local bare remote
  (`tests/integration/test_github_publish_local_push.py`): the branch really
  lands on the remote with the expected commit, the push argv carries no
  force, the default branch is refused before any subprocess runs, and a
  remote base that moved since verification is refused as stale. The `gh` CLI
  is the **only** stubbed boundary there -- every `git` command is a real
  subprocess;
* an injectable `CommandRunner` (`RecordingCommandRunner`) records every argv
  array, so tests assert the exact push refspec and `gh pr create` arguments,
  and prove that gate failures produce **no calls at all**;
* covered cases: dedicated-branch push, default branch untouched, draft flag,
  body contents, both idempotency layers, branch conflict without force push,
  zero side effects on rejected gates, and secret/ANSI redaction.

No test requires network access, credentials, or a real GitHub repository.

## Known gaps / residual risk

* A real end-to-end run against github.com has been exercised for the
  **advisory PR review** path. On 2026-12-06, preview and `--publish` against
  KUNDURUHIMANEESHREDDY/CodeMend PR #67 posted one batched COMMENT review with
  two inline comments at the correct lines; the re-run was idempotent and a
  personal token could not create a check run (documented fallback). On
  2026-12-15, the automatic workflow ran on smoke PR #68 (run `49602633359`):
  the `codemend/review` check run was created with conclusion `neutral`, one
  batched walkthrough review and its inline `python-eval` finding were posted
  by `github-actions[bot]`, and the PR was closed without merging. The
  repository Actions policy allows `pull_request_target` only for
  `.github/workflows/pr-review.yml`. The **publication** path is still
  validated only against a local bare remote: the full `github publish` flow
  against github.com (API/PR creation) remains unproven, and the `gh` boundary
  is simulated in tests. Auth/rate-limit mapping is unit- and integration-tested
  against simulated `gh`/`git` failures.
* Git push authentication relies on the machine's credential configuration
  (installed by `gh auth login`). AutoFix deliberately does not manage tokens.
* `docs/cli-reference.md` now documents the real command; the pre-change text
  that described `github publish` as unimplemented was corrected.
* The CLI option `--draft-pr` has no negative form, so the terminal workflow is
  always draft; the service accepts `draft=False` for programmatic callers and
  honours `github.default_draft_pr`.
* Publication attempts that fail a gate are not (yet) written as rejection
  audit events; only successful publications are recorded
  (`github_publication`).
