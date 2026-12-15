# Supported matrix

This document is the authoritative statement of **what CodeMend currently
supports**. It is deliberately conservative: spec section 19 item 5 forbids
describing scanners, sandboxing, or publication as working unless they were run
and tested. If a row is not here, it is not supported.

The validated scanner matrix is `phase2.python.v1`
(`src/autofix_os/scanners/matrix.py`). Everything outside it is either
experimental (registered but not part of the validated set) or out of scope.

## Platform matrix

| Component | Requirement | Verified how | Status |
|---|---|---|---|
| Python | **3.11 or newer** | `pyproject.toml` `requires-python = ">=3.11"`; `doctor` fails below 3.11 | Required |
| Operating systems | Windows, Linux, macOS | CI matrix (`ubuntu-latest`, `windows-latest`, `macos-latest`) x Python 3.11/3.12; local verification on Windows only | Supported target |
| Git | A working `git` on `PATH` | `codemend doctor` -> "Version Control / Git" | Required |
| GitHub CLI (`gh`) | Any recent version, authenticated | `codemend doctor` -> "GitHub / GitHub CLI (gh)" | Required only for `github publish` / `github scan` |
| SQLite | Bundled with CPython | `codemend doctor` -> Storage; `codemend db check` | Built in |
| Docker | Docker CLI + running daemon + configured image | `codemend doctor` -> "Sandbox / Repair Execution" | Required for the default `sandbox.runtime = "docker"` repair path |
| Real LLM provider | Any OpenAI-compatible HTTP endpoint + API key + explicit consent | `tests/integration/test_llm_provider_live_loopback.py` over real HTTP against a loopback server | Supported, live vendor unvalidated |

Notes:

- **Repair fails closed unless the container runtime is usable.**
  `sandbox.runtime = "docker"` (the default) is accepted only when the Docker
  CLI resolves, the daemon answers and `sandbox.docker_image` is present;
  otherwise `repair`, `run --mode propose|autofix` and `verify` refuse before
  any side effect. When it is usable, repository tests, `py_compile` and the
  patch-generation ruff calls run in a disposable container. The path was
  proven on the machine this was built on: the image was built and a real
  repository suite ran inside it
  (`tests/integration/test_sandbox_container_real.py`,
  `tests/integration/test_sandbox_prove_real.py`), and `codemend sandbox prove`
  exercises the same path on demand. Set `sandbox.runtime =
  "process"` to opt into **trusted-local** execution - a convenience mode, not
  isolation. `doctor` reports the distinction.
- **The sandbox image must be built once.** The default
  `sandbox.docker_image` is `autofix-sandbox:scanner-tools`; build it with
  `docker build -t autofix-sandbox:scanner-tools docker/sandbox-image`. The
  image carries the interpreter, pytest and the scanner tools, so a scanner
  run inside the container is a real run of them. The preflight is fail-closed
  on a missing image, so repair refuses until it exists
  (`sandbox/preflight.py:48`).
- There is no packaged standalone executable. Install as a Python package; spec
  section 14.1 says not to claim standalone packaging until it is tested on each
  target OS.

## Validated scanner matrix (`phase2.python.v1`)

Five Python scanners are validated end to end against **real installed
binaries** by `tests/integration/test_phase2_real_scanners.py`. That module
skips (never silently passes) when a required binary is missing, and rejects
mocked scanners.

| Scanner id | Tool | Category | Requires network | Default |
|---|---|---|---|---|
| `ruff` | ruff | Lint / code quality | No | Yes |
| `mypy` | mypy | Static type checking | No | Yes |
| `bandit` | bandit | Python security | No | Yes |
| `pip-audit` | pip-audit (JSON) | Dependency vulnerabilities | Usually (advisory DB) | Yes |
| `detect-secrets` | Yelp detect-secrets | Secrets | No | Yes |

`scanners.enabled` defaults to exactly this list
(`SUPPORTED_SCANNER_IDS`). The Phase 2 acceptance test proves, using the real
`ScanService` and CLI:

- every seeded defect in `tests/fixtures/phase2_python_app` is found by the
  scanner responsible for it (ruff F401/B006, mypy `return-value`, bandit
  B105/B324/B602/B301/B506, the fake AWS key, a GitHub token, the PyYAML
  advisory);
- a clean fixture yields `completed` + zero findings;
- a non-Python project yields `unsupported` - a reported gap, never a silent
  clean;
- a missing binary yields `not_installed` and exit `4`;
- a scanner exceeding its budget yields `timed_out` and exit `4`;
- an unknown scanner id is a configuration error (exit `2`), while the
  historical `osv` alias resolves to `osv-scanner`;
- every finding's evidence resolves to a checksummed artifact whose bytes hash
  to exactly that checksum, and the fake AWS key never appears in stored text;
- two scans produce identical fingerprints;
- a scan leaves the scanned tree byte-for-byte unchanged.

## Experimental adapters

These are registered and will run when explicitly named in
`scanners.enabled`, but they are **not** part of the validated matrix. Their
parsers are unit-tested against synthetic tool-shaped output, not against a
real binary version.

| Scanner id | Category |
|---|---|
| `secrets-regex` | Secrets (regex, no binary) |
| `semgrep` | Multi-language static analysis (network for rules) |
| `gitleaks` | Secrets, working tree + history |
| `trivy` | Dependencies + misconfiguration |
| `checkov` | Infrastructure as code |
| `pyright` | Type checking (Node-based) |
| `osv-scanner` | Dependency vulnerabilities |
| `eslint` | JavaScript lint (built-in rules; repo ESLint config never loaded) |
| `tsc` | TypeScript type checking (`tsconfig.json` required) |

`eslint` and `tsc` were exercised against the real binaries on 2026-12-15
(eslint 9.39.5, tsc 5.9.3) by `tests/integration/test_js_scanners_real.py`,
which skips when they are absent. They are not in the validated matrix because
the sandbox image does not carry Node tools yet, so `scanner-versions.toml`
does not pin them. `eslint` always runs with `--no-config-lookup` and a fixed
rule set (`no-eval`, `no-implied-eval`, `no-new-func`, `no-unused-vars`) so
repository-provided ESLint config (executable JavaScript) is never loaded; a
TypeScript-only project reports `unsupported` for `eslint`, never a clean
result. On Windows, point `scanners.tool_paths` at the `.cmd`/shim paths or
ensure `eslint`/`tsc` resolve on `PATH`.

Aliases resolve through `SCANNER_ALIASES`: `osv` -> `osv-scanner`,
`detect_secrets` -> `detect-secrets`, `pip_audit` -> `pip-audit`,
`secrets` -> `secrets-regex`.

A scanner that is missing, crashed, or timed out is recorded as
`not_installed`, `failed` or `timed_out`; it is never reported as a clean scan.
Required scanners accumulate into `scanners_failed` and force exit `4`.
`scanners.optional` names scanners whose absence does not fail the run (still
reported as a gap).

## Language support

Language **detection** (`src/autofix_os/discovery/language_detector.py`) maps
extensions and manifests for Python, JavaScript, TypeScript, Java, Kotlin, Go,
Rust, C#, Ruby, PHP, C and C++.

Language **analysis** is a function of the enabled adapters, not detection:

| Language | Detection | Analysis today |
|---|---|---|
| Python | Yes | Validated: ruff, mypy, bandit, pip-audit, detect-secrets |
| JavaScript / TypeScript | Yes | Experimental: `eslint` + `tsc` adapters (real-tool checked when installed) and Semgrep (rule-dependent) |
| Go, Rust, C#, Ruby, PHP, C, C++ | Yes | No dedicated validated adapter; file-based secret/dependency scanning only |
| Everything else | Reported as unsupported | None |

Detection is advisory: a repository can be detected as, say, Go and still
produce zero findings because no Go-aware adapter is enabled. **Do not read a
clean scan as "this project is fine"** (spec section 2.4, exit code 0).

## Repair and verification support

Repair is available through `codemend repair` and
`codemend run --mode propose|autofix`.

| Aspect | Status |
|---|---|
| Isolation | Disposable Git worktree per attempt; the user's active working tree is not modified |
| Sandbox | Executor seam: `docker` (disposable container, default) when usable, else fail closed; `process` is trusted-local, **not** isolation. Container path unit-tested, not live-daemon tested. The scanner tools follow the same decision through a context-local seam (`sandbox/seam.py`) and are carried by the image `autofix-sandbox:scanner-tools` (`docker/sandbox-image/Dockerfile`); a tool the image does not carry is reported unavailable, never as a clean result |
| Diagnosis / planning | No model by default (`llm.provider = "none"`, `src/autofix_os/llm/llm.py:475`); `mock` is an explicit opt-in; real OpenAI-compatible provider when configured with consent, key and endpoint |
| Patch generation | `ruff check --fix <finding file>` and `ruff format <finding file>` in the worktree (scoped, so unrelated files are not reformatted), plus a validated custom diff when supplied |
| Diff policy | Changed-file and line limits; an always-protected core (test tree, `conftest.py`, CI workflows, the runner configs `pyproject.toml`/`pytest.ini`/`tox.ini`/`setup.cfg`, the pytest-shadowing files `pytest.py`/`pytest/`/`sitecustomize.py`/`usercustomize.py`, `SECURITY.md`, lint/type config) can never be modified or deleted, and `policy.forbid_protected_path_edits = false` relaxes only the operator's own `policy.protected_paths` (`src/autofix_os/security/path_safety.py:202`; `src/autofix_os/patching/diff_policy.py:73`); diff paths are read by one shared parser that also understands git's C-quoted and timestamped headers (`src/autofix_os/security/path_safety.py:368`) |
| Verification | `VerificationEngine` (`verification/engine.py`): patch integrity (SHA-256), base freshness, patch apply, diff policy (binary changes are judged from the changed files' bytes, `src/autofix_os/security/binary_policy.py:105`), workspace check, syntax (`py_compile`), tests, originating-scanner rescan (through the same sandbox seam as everything else, `src/autofix_os/scanners/broker.py:206`), secret rescan, new high/critical findings |
| Verification gate | A patch is `verified` only when the gate passes; skipped/inconclusive required checks never verify |
| Independent verify | `codemend verify` re-runs the checks from a fresh worktree against the stored patch artifact |
| Publication | Real `git push` + `gh pr create` on a dedicated `autofix/...` branch; non-force; draft by default; no auto-merge or deploy; the remote base is revalidated with `git ls-remote` and the remote URL is validated and passed after `--` (`src/autofix_os/github/publish.py:150`, `:551`). The push is proven over a real transport against a local bare remote (`tests/integration/test_github_publish_local_push.py`); only the `gh` CLI boundary is stubbed, so the GitHub API and the PR step remain unproven |
| Container test execution | **Implemented and proven** via `sandbox/executor.py`: the image was built and a real repository suite ran inside it (`tests/integration/test_sandbox_container_real.py`, `tests/integration/test_sandbox_prove_real.py`), and `codemend sandbox prove` exercises the same path on demand. No adversarial escape attempt has been made against the container boundary |

Eligibility is restricted by policy (`allowed_repair_categories` defaults to
`code_quality`, `lint`, `formatting`, `type_error`; risk tier allowlist defaults
to `["A"]`; confidence must be `high`). Categories such as `auth`, `crypto`,
`secrets`, `migration`, `ci`, `deploy` and `infra` are classified high risk and
are not auto-repaired.

## State, backup and operations

| Capability | Command | Status |
|---|---|---|
| SQLite state (WAL) | automatic | Implemented |
| Backup (WAL-safe, checksummed) | `codemend backup create DIR` | Implemented and tested |
| Restore (verified, atomic, rollback) | `codemend backup restore DIR [--force]` | Implemented; checksum, schema and failed-swap rollback paths tested |
| Integrity report | `codemend db check [--json]` | Implemented |
| Audit log follow | `codemend logs --follow` | Implemented |
| Audit chain anchor | `codemend doctor` | Implemented; the entry hashes and the anchor (event count + head hash) are HMAC-SHA256 under a key held outside the database (`<config dir>/audit-chain.key`, or `AUTOFIX_AUDIT_KEY`), so a deleted tail or a wiped table is reported as not-ok and a database writer without the key can forge neither (`src/autofix_os/audit/audit.py`; `src/autofix_os/audit/chain_key.py`; `tests/unit/test_audit_anchor.py::test_a_wiped_table_is_detected`). Tamper-evident against a writer who does not hold the key; not signed, and a writer on the same OS account that can read the key file can still forge it |
| Process-tree termination on timeout | scanner broker | Implemented; Windows branch tested, POSIX `killpg` tested through WSL |

## Explicitly out of scope for this release

- Web dashboard and HTTP API (spec section 19 item 2). The code under
  `src/autofix_os/api/`, `src/autofix_os/dashboard/`,
  `src/autofix_os/auth/` and `src/autofix_os/main.py` is legacy and
  unsupported.
- Hosted/multi-tenant execution, PostgreSQL, Redis, and shared workers.
- Automatic merging or deployment of any repair.
- Standalone signed binaries and SBOM generation.
- Dynamic security testing and performance profiling.
- Database or artifact encryption.
