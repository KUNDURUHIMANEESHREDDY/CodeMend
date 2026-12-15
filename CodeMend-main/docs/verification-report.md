# AutoFix OS — Independent Verification Report

**Verifier:** independent subagent (read-only w.r.t. source)  
**Repository:** `C:\Users\himan\Downloads\repair`  
**Report path:** `docs/verification-report.md`

> **Historical snapshot.** This report was produced before the independent
> verification engine, the real OpenAI-compatible provider, GitHub publication,
> the backup/restore commands, and the Phase 2 scanner fixes landed. It is kept
> as an audit trail, not as current status. For current capability claims see
> [`supported-matrix.md`](supported-matrix.md) and the README. The four failing
> tests listed in section 2 were fixed; the stale claims it flags in
> `architecture.md`, `security.md`, `supported-matrix.md` and `README.md` have
> since been corrected.

> **Superseded again after a later security/correctness pass.** Since this
> snapshot, the container execution path was wired through
> `sandbox/executor.py` (unit-tested with an injected broker; no live daemon was
> available), the fail-closed preflight now checks the CLI, daemon and image,
> children got a positive environment allowlist, repository policy became an
> allowlist that can only narrow, a repair patch can no longer modify protected
> tests/CI/security/lint files, and `apply` requires persisted `verified`
> evidence. A later defect was also fixed: verified patches were being stored
> redacted, which corrupted the diff and its checksum, so a verified
> secret-removal patch could not be re-applied or re-verified. `verified_patch`
> artifacts are now stored unredacted with an exact checksum; display paths
> redact at render time instead. The sections below are kept as history.
> Current status: [`supported-matrix.md`](supported-matrix.md).
>
> **The container sentence above is superseded as well.** Since that paragraph
> was written, the container path was proven on the machine this was built on:
> the image was built and a real repository suite ran inside it
> (`tests/integration/test_sandbox_container_real.py`,
> `tests/integration/test_sandbox_prove_real.py`), and `autofix sandbox prove`
> exercises the same preflight and executor the repair uses. The real LLM
> provider is exercised over real HTTP against a loopback OpenAI-compatible
> server (`tests/integration/test_llm_provider_live_loopback.py`). The
> paragraphs above are kept as history; the current claims live in
> [`supported-matrix.md`](supported-matrix.md) and
> [`threat-model.md`](threat-model.md).

## 1. Environment

| Item | Value |
|---|---|
| OS | Windows (win32) |
| Python | 3.11.9 (`C:\Users\himan\AppData\Local\Programs\Python\Python311\python.exe`) |
| Venv created | `C:\Users\himan\Downloads\_verify_venv` via `python -m venv` (outside repo) |
| Install command | `pip install -e ".[dev,scanners]"` (run from repo root) |
| pip | 26.2.1 (upgraded from 24.0 during install) |
| ruff | 0.17.1 |
| mypy | 2.4.0 |
| pytest | 9.1.1 |
| pytest-asyncio | 1.4.0 |

Install completed successfully (`Successfully installed ... autofix-os-0.1.0`).

### Environment-specific skips / warnings

- **Docker daemon not responding** (`doctor`: `Sandbox / Docker Runtime` = WARN). Docker is optional and not used by scan/repair.
- **Missing scanner binaries** (doctor FAIL): `semgrep`, `gitleaks`, `osv-scanner` (OSV-Scanner), plus `trivy`/`checkov`/`pyright` as WARN. Required Phase 2 tools (`ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets`) are present.
- At the time: no real LLM provider (`MockLLMProvider`).

## 2. Gate results

| Gate | Command | Result |
|---|---|---|
| Ruff | `ruff check src tests` | **PASS** — "All checks passed!" |
| mypy | `mypy` (default config) | **PASS** — "Success: no issues found in 102 source files" |
| pytest | `pytest -q` | **204 passed, 4 failed** (208 collected) |
| Phase 2 real-scanner integration | included in pytest (12 tests) | 9 passed, 3 failed (see Discrepancies) |
| CLI smoke | `autofix version/config/policy/scan` | version 0.1.0; config/policy show OK; scan on temp repo exits 0 |

### Failing tests

1. `tests/integration/test_phase2_real_scanners.py::test_non_python_project_reports_unsupported_not_clean`
2. `tests/integration/test_phase2_real_scanners.py::test_missing_executable_is_not_installed_and_exit_four`
3. `tests/integration/test_phase2_real_scanners.py::test_timed_out_scanner_is_distinct_and_exit_four`
4. `tests/unit/test_additional_scanners.py::test_checkov_list_of_blocks_parsed`

## 3. Type gate audit

### pyproject.toml `[tool.mypy]`

Confirmed (from `pyproject.toml`):

```toml
[tool.mypy]
python_version = "3.11"
strict = true
packages = ["autofix_os"]
mypy_path = "src"
```

- `strict = true` — yes.
- `packages = ["autofix_os"]` — yes, covers the whole package.
- **No `exclude` carve-out** — confirmed; no `exclude` key present. This matches the changelog claim that the legacy web layer is now typed (but see Docs audit: README/CHANGELOG still say it is excluded).

### `type: ignore` / `cast(` / `# type:` search across `src/`

- `type: ignore` (any spacing): **0** occurrences.
- `cast(`: **0** occurrences.
- `# type:`: **0** occurrences.
- `Any` usage: **305** occurrences total. Concentrated in `api/routes.py` (36), `application/export_service.py` (22), `llm/llm.py` (15), `application/scan_service.py` (14), `artifacts/registry.py` (14), `findings/normalizer.py` (12), scanner adapters (6–11 each). Mostly `dict[str, Any]` for JSON payloads and adapter output; mypy `strict` still passes because these are explicit annotations, not untyped holes.
- `# noqa`: **5** occurrences, all justified:
  - `application/export_service.py:167,175` (`BLE001`)
  - `application/scan_service.py:359` (`BLE001`)
  - `cli/doctor.py:122` (`BLE001`)
  - `cli/main.py:288` (`E402`)
- Bare `except:`: **0** in `src/` and `tests/`.

### mypy file coverage

- mypy reports **102 source files**; filesystem has **101 `.py` files** under `src/` (excluding caches). Off by one; likely a mypy counting quirk (no `.pyi` files present). Not a gate weakness.
- Re-run `mypy --strict --warn-unused-ignores`: **success, 102 files, no stale ignores.**

### ruff config (`pyproject.toml`)

- `select = ["E", "F", "I", "B", "UP", "SIM"]`; `ignore = ["E501", "B008"]`.
- No `per-file-ignores` section.
- `extend-exclude = ["tests/fixtures"]` (documented: seeded defect fixtures).
- No `TC`/`ANN` rules selected, but typing is enforced by mypy `strict`, so the gate is not meaningfully weakened. `B008` ignore is needed for FastAPI `Depends` defaults.

## 4. Docs audit

### Verified claims (code matches docs)

- **Container sandbox not used at the time** — `ContainerSandboxBroker` is defined in `src/autofix_os/sandbox/container_broker.py` but is not imported/called by `ScanService` or `RepairService`; `scanners/broker.py` is a plain host subprocess runner. Docs accurate.
- **`github publish` never pushes / never calls `gh pr create`** — `GitHubService.publish_pull_request` (`application/github_service.py`) runs gate checks and returns a dict with `"status": "published"`; no `git push` or `gh pr create` anywhere in the method. Docs accurate (and warn that `"published"` is misleading).
- **`autofix verify` only checks diff string exists** — `commands.py:verify_cmd` loads the run, calls `get_diff`, raises `AutoFixError` if empty, otherwise prints `[PASS]`. No checks executed. Docs accurate.
- **`logs --follow` ignored** — `logs_cmd` accepts `--follow` but never uses it; one-shot dump. Docs accurate.
- **No real LLM provider at the time** — `RepairService.__init__` defaults `llm_provider` to `MockLLMProvider()`; `llm.py` contains only `FakeLLMProvider`/`MockLLMProvider` and `FallbackLLMProvider`. Docs accurate.
- **Scanner adapters unit-tested against mocked broker** — `tests/unit/test_additional_scanners.py` injects fake brokers. Docs accurate.
- **Language detection list** matches `language_detector.py` (`EXT_LANGUAGE` + `MANIFESTS`).
- **Default `scanners.enabled`** is `["ruff", "bandit", "gitleaks", "osv", "semgrep"]` and `osv` resolves via alias to `osv-scanner` (`registry.py:SCANNER_ALIASES`). Docs accurate.

### Doc inaccuracies (overstatement / stale)

1. **README.md and CHANGELOG.md claim the legacy web layer is excluded from the mypy gate.**  
   README: "it is excluded from the mypy gate in `pyproject.toml`".  
   CHANGELOG: "They are excluded from the mypy gate".  
   **False**: `pyproject.toml` has no `exclude`; mypy ran over all 102 source files including `api/`, `auth/`, `dashboard/`, `main.py`. These docs are stale and contradict the code.

2. **Adapter count is wrong.** README and `supported-matrix.md` say "Ten adapters are registered" and list 10. `SCANNER_REGISTRY` actually contains **12** (`ruff`, `mypy`, `bandit`, `pip-audit`, `detect-secrets`, `secrets-regex`, `semgrep`, `gitleaks`, `trivy`, `checkov`, `pyright`, `osv-scanner`). Missing from docs: `pip-audit` and `detect-secrets`. Note `default_scanners()` returns all 12.

3. **Exit code 4 semantics vs. unsupported scanners.** Docs (`operations.md`, `cli-reference.md`, README) say exit 4 when "a scanner failed or was unavailable". Code (`scan_service.py`) only adds to `required_failed` for `not_installed`/`timed_out`/`failed` (and exceptions); `unsupported` and `skipped` are gaps (`scanners_not_run`) but do **not** set exit code 4. Empirically, a scan with an unsupported scanner (e.g. `pip-audit` on a repo with no manifest) exits **0** (verified during smoke). This is a real discrepancy between documented and actual behavior. The adapter contract explicitly says `unsupported` is not a failure, so code is internally consistent; docs overstate.

4. **README install command** `pip install -e ".[dev]"` does not install scanner binaries needed by the Phase 2 gate; should be `.[dev,scanners]` (or `.[phase2]`). Minor.

## 5. Discrepancies (specific)

### D1 — `test_checkov_list_of_blocks_parsed` expects `/main.tf`

- Test (`tests/unit/test_additional_scanners.py:475`) asserts `res.findings[1]["file_path"] == "/main.tf"`.
- Code (`scanners/checkov_adapter.py` uses `to_repo_relative`, defined in `scanners/adapter.py:to_repo_relative`) strips the leading `/` for root-anchored POSIX paths, producing `"main.tf"`. The first checkov test expects `"Dockerfile"` (stripped), consistent with relativisation.
- **Verdict:** The test is the outlier; code follows its documented contract ("Checkov's `file_path` is root-anchored (leading `/`), so it is relativised"). Fix the test expectation to `"main.tf"`. Do not change code.

### D2 — `test_non_python_project_reports_unsupported_not_clean` expects exit_code 4

- Test asserts `result.exit_code.value == 4` for a non-Python project where every Python scanner reports `unsupported`.
- Code returns **0**: `unsupported` is not in `FAILURE_STATUSES`, so `required_failed` stays empty; with no findings, `violates_threshold` is false → `ExitCode.SUCCESS`. `status` is `"incomplete"` and `clean` is `False`, so the run is still honestly reported as not clean.
- **Intended contract (per spec/adapter doc):** `unsupported` is a gap, not a failure. Exit code 4 means "failed/timed out/unavailable". Whether "unavailable" includes "not applicable" is ambiguous, but the adapter contract (`adapter.py` docstring) explicitly excludes `unsupported` from `FAILURE_STATUSES`. Therefore the code's 0 is defensible and the test's expectation of 4 is the questionable one. Either relax the test to accept 0 (with `status == "incomplete"`, `clean is False`) or redefine exit code 4 to cover any `scanners_not_run`. Recommend clarifying the contract in docs first.

### D3 — `test_missing_executable_is_not_installed_and_exit_four` fails (exit 3 vs 4)

- Bandit pointed at a missing executable → `not_installed` (correct). But the seeded fixture also produces high-severity findings from other scanners, so `violates_threshold` is true → code returns `ExitCode.POLICY_VIOLATION` (3), which takes precedence over `required_failed` (4).
- Root cause: precedence order in `scan_service.py` (`if violates_threshold` before `elif required_failed`). The test assumes scanner-unavailability dominates threshold violations.
- **Verdict:** Discrepancy between test expectation and code precedence; spec does not state precedence. Recommend deciding whether scanner failure should dominate (then reorder) or whether the test should use a clean fixture.

### D4 — `test_timed_out_scanner_is_distinct_and_exit_four` fails (status not_installed, not timed_out)

- Test injects `tool_paths = {"bandit": f"{sys.executable} {slow_tool}"}` (a command string with arguments).
- `build_scanner`/`_with_binary` passes this string verbatim as `bandit_bin`, so the adapter invokes a single nonexistent executable → `not_installed`, never reaching the timeout path.
- Root cause: `tool_paths` values are treated as a single executable path, not a shell command. The adapter's contract (one binary path) is internally consistent; the test's injection method is incompatible with it.
- **Verdict:** Test injection bug, not a code bug. To exercise timeout, use a single executable wrapper or extend the adapter to split (not recommended; changes security-relevant command construction).

### D5 — Adapter count mismatch (12 vs 10)

- See Docs audit item 2. `SCANNER_REGISTRY` has 12 entries; docs say 10.

### D6 — Legacy web layer mypy claim (stale docs)

- See Docs audit item 1.

## 6. Verdict

**FAIL** — the full gate is not green: 4 tests fail (3 in the Phase 2 real-scanner acceptance module, 1 in unit scanner parsing), and documentation contains stale/inaccurate claims (legacy web layer still "excluded from mypy", adapter count 10 vs 12, and exit-code-4 semantics that do not match code for unsupported scanners). The type gate itself (ruff + mypy strict over all 102 files) and the core scan/CLI smoke pass.

Justification: an independent verifier cannot call the gate PASS while the Phase 2 acceptance module (the project's stated end-to-end proof) has 3 failing cases, even though 2 of those failures trace to test-injection/prece issues rather than production defects. The type gate is sound (no `type: ignore`, no `cast`, no excludes, strict mode, warn-unused-ignores clean).

## 7. Recommended fixes (describe only; verifier did not modify code)

1. **Docs:** Update `README.md` and `CHANGELOG.md` to state that the legacy web layer is now included in the mypy gate (102 files, strict). Remove "excluded" wording.
2. **Docs:** Correct adapter count from 10 to 12 everywhere (`README.md`, `supported-matrix.md`), and add `pip-audit` and `detect-secrets` rows.
3. **Docs/contract:** Clarify whether `unsupported` scanners map to exit code 4. If yes, update `scan_service.py` exit-code logic to treat `scanners_not_run` as 4 (and decide precedence vs threshold). If no, update docs/tests to state unsupported → 0 with `status=incomplete`.
4. **Tests:** Fix `test_checkov_list_of_blocks_parsed` expectation to `"main.tf"`.
5. **Tests:** Reconcile `test_missing_executable_is_not_installed_and_exit_four` with threshold precedence (use a clean fixture or reorder precedence deliberately).
6. **Tests:** Fix `test_timed_out_scanner_is_distinct_and_exit_four` injection to use a single executable wrapper instead of a command string.
7. **Install docs:** Change README install snippet to `.[dev,scanners]` (or `.[phase2]`).
8. (Optional) Reconcile mypy's 102-file count with the 101 `.py` files on disk.
