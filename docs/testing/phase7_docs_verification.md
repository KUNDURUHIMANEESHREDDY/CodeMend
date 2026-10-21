# Phase 7 documentation verification

> **Historical snapshot.** This is the Phase 7 verification record, produced
> against the tree as it was at the time. It is kept as an audit trail, not as
> current status: some of what it certifies has since been superseded - the
> `doctor` LLM row it observed with the mock provider, the container path it
> could not exercise against a live daemon, and the line numbers it quotes.
> The commands and defaults it is cited for are the ones in
> [`../cli-reference.md`](../cli-reference.md) and `pyproject.toml`; the
> current capability claims are in
> [`../supported-matrix.md`](../supported-matrix.md),
> [`../threat-model.md`](../threat-model.md), [`../security.md`](../security.md)
> and the README. The findings below are kept as history.

Independent, adversarial verification of the Phase 7 (docs-only) documentation
work. The verifier reads the artifact and the code, runs the real CLI, and does
not accept author summaries.

## Round 1

- Scope: the CURRENT (pre-edit) text of `docs/operations.md` and
  `docs/backup-restore.md`.
- Baseline: `C:\Users\himan\Downloads\repair` at the start of Phase 7; Python
  3.11.9; CLI run as `$env:PYTHONPATH="src"; python -m autofix_os.cli.main ...`.
- Method: every factual claim classified TRUE / FALSE / STALE / UNVERIFIED
  with `file:line` evidence or an exact command and its observed output.
  Scratch state was created under `%TEMP%\afos-verify` via
  `AUTOFIX_CONFIG_DIR` / `AUTOFIX_DATA_DIR`, so the developer's real state
  directory was never modified.
- Verdict summary: 55 verified-TRUE claims, 10 FALSE/STALE claims, 4 partially
  true but materially incomplete claims, 5 UNVERIFIED claims.

### A. Verified TRUE claims (55)

Evidence abbreviations: `OPS` = `docs/operations.md`, `BR` =
`docs/backup-restore.md`.

1. `OPS:10` Python 3.11+ and Git required, Docker/gh optional — `pyproject.toml:10`
   `requires-python = ">=3.11"`; `cli/doctor.py:29-73` (Git error, Docker warning).
2. `OPS:13-22` `pip install -e ".[dev]"`; `.[dev]` = test/lint/type tooling, runtime
   install drops the extra — `pyproject.toml:54-61`.
3. `OPS:24-26` console script `autofix = "autofix_os.cli.main:main"`, same entry
   point as `python -m autofix_os.cli.main` — `pyproject.toml:51-52`; observed
   `version` identical either way.
4. `OPS:29-30` `autofix version` prints `AutoFix OS version 0.1.0` — observed
   (exit 0).
5. `OPS:36-42` module invocation form — observed; `OPS:263-267` RuntimeWarning is
   real, harmless, and caused by `autofix_os/cli/__init__.py` importing the module
   (observed on every `python -m` run).
6. `OPS:46-47` `init` creates config dir + data/artifacts/worktrees dirs, writes
   `config.toml`, creates the SQLite schema — `cli/main.py:123-151`,
   `config/loader.py:124-184`; observed.
7. `OPS:50-51` `init` does not overwrite an existing `config.toml`; `--force` does —
   `config/loader.py:129-131`.
8. `OPS:60` `doctor` exits 0 when no check is `error`, 4 when any check is `error` —
   `cli/main.py:161,184-185`; observed 4 (real config) and 0 (fresh matrix config).
9. `OPS:89-91` the `[PASS]` LLM row reflects the mock provider, not a real model —
   `cli/doctor.py:323-332`; observed.
10. `OPS:93-95` `--json doctor` emits `category`, `name`, `status`
    (`ok`/`warning`/`error`/`skipped`), `message`, `details`, `remediation` —
    `cli/main.py:163-180`; observed.
11. `OPS:99-101` paths come from `platformdirs` with app name/author `AutoFixOS`,
    overridable via `AUTOFIX_CONFIG_DIR` / `AUTOFIX_DATA_DIR` —
    `config/paths.py:11-12,33-48`.
12. `OPS:104,107-121` the quoted `config show --paths` table is byte-for-byte the
    observed output, including the doubled Windows directory and identical
    `config_dir`/`data_dir`.
13. `OPS:123-126` the doubling is `platformdirs` appending the author on Windows;
    spec 8.1 does suggest `%LOCALAPPDATA%\AutoFixOS\` — observed; spec:479-480.
14. `OPS:128-129` cross-reference to `backup-restore.md` for Linux/macOS paths —
    file exists and contains them.
15. `OPS:136-141` `config show`, `--json config show`, `config validate`,
    `config validate -c`, `policy show`, `policy validate <file>` all exist with
    those flags — `cli/main.py:192-283`; observed help + runs.
16. `OPS:146-159` precedence order (built-in defaults -> user `config.toml` ->
    repo policy -> env -> CLI overrides) — `config/loader.py:62-121`.
17. `OPS:150-153` repo policy is sanitised: it cannot set `llm.api_key`,
    `github.token`, `sandbox.runtime`, `sandbox.deny_network`, anything under
    `storage` — `config/loader.py:16-24,47-59`.
18. `OPS:154-159` env mappings `AUTOFIX_POLICY_MODE`/`AUTOFIX_MODE`,
    `AUTOFIX_LLM_PROVIDER`, `AUTOFIX_LLM_API_KEY`/`OPENAI_API_KEY`,
    `AUTOFIX_SANDBOX_RUNTIME` — `config/loader.py:88-102`.
19. `OPS:160-161` the CLI exposes no per-setting flags; the CLI-overrides layer is
    programmatic — `cli/main.py` has no such options.
20. `OPS:167` `policy.mode` default `report` — `config/schema.py:62`.
21. `OPS:168` `failure_severity_threshold` default `high`; a high/critical finding
    forces exit 3 — `config/schema.py:69`, `application/scan_service.py:118-126`.
22. `OPS:169` default `allowed_repair_categories` matches — `config/schema.py:63-65`.
23. `OPS:170` default `risk_tier_allowlist = ["A"]` — `config/schema.py:66`.
24. `OPS:172` `scanners.timeout_seconds = 300` — `config/schema.py:24`.
25. `OPS:173` `llm.provider = mock` and no real provider implementation exists —
    `config/schema.py:43`; `llm/llm.py` ships only `FakeLLMProvider` and
    `FallbackLLMProvider` (no HTTP provider).
26. `OPS:174` `sandbox.runtime = docker` is declared but unused by the execution
    path — `config/schema.py:54`; `sandbox/container_broker.py` has no call site
    outside the `sandbox` package (grep for `get_broker`/`SandboxBroker`).
27. `OPS:175` `sandbox.deny_network = true`, not enforced outside the container
    broker — `config/schema.py:56`; broker never instantiated.
28. `OPS:176-177` `artifact_retention_days = 30`, `audit_retention_days = 90` —
    `config/schema.py:92-93`.
29. `OPS:187-199` exit-code table is exactly `domain/exit_codes.py:6-14` and
    exactly spec section 2.4 (spec:156-165).
30. `OPS:201-204` `unsupported`/`skipped` are gaps, not failures: run status
    `incomplete`, `clean = false`, exit 0 (not 4) — `application/scan_service.py:423-441,484-495`;
    observed: `pip-audit` `unsupported` -> `status=incomplete`, `clean=false`;
    `semgrep` in `scanners.optional` and missing -> exit 0, `incomplete`.
31. `OPS:206-217` practical mappings all hold: `scan`/`run` 3 on threshold, 4 on
    required scanner failure; `doctor` 4; `repair` 5/0; GitHub 7; config/policy
    validation 2; unhandled exception 1 — `cli/commands.py`,
    `application/repair_service.py:331-338`, `cli/main.py:297-315`; observed
    exit 3, exit 4, exit 2.
32. `OPS:221-252` every workflow command and flag exists as written (`runs
    --limit`, `findings --severity`, `repair --finding`, `diff --finding`,
    `export patch --output`, `apply --branch`, `report --format/--output`,
    `clean --no-dry-run`) — observed `--help` for each.
33. `OPS:254-255` `scan .` works on a non-Git directory in report mode; repair
    modes require Git — `application/scan_service.py:279-280`.
34. `OPS:269-272` the Docker "daemon is not responding" warning is expected and
    Docker is not used by scan/repair — observed WARN row; broker unused.
35. `OPS:280-283` exit 3 means a finding met the threshold — observed.
36. `OPS:285-290` exit 4 means a scanner failed/timed out/was unavailable, and the
    run carries `error_summary` — `application/scan_service.py:514-515`; observed.
37. `OPS:292-295` exit 0 only means no blocking condition for the scanners that
    ran — `application/scan_service.py:495`.
38. `OPS:297-300` human `config show` loses `[section]` headers because Rich eats
    them — observed (config file itself unchanged).
39. `OPS:302-305` `verify` only asserts a diff string exists; no checks run —
    `cli/commands.py:389-407`.
40. `OPS:307-310` `github publish` performs no push and no `gh pr create`; returns
    `status: "published"` — `application/github_service.py:150-175`.
41. `OPS:312-314` `logs --follow` is accepted and ignored — `cli/commands.py:467-481`.
42. `BR:3-4` all durable state is a local SQLite DB plus an artifact directory (and
    the config file) — `config/paths.py:50-53`.
43. `BR:6-10` there is no `backup`, `restore`, or `db check` subcommand — observed
    `--help` (no such commands); `docs/cli-reference.md:478-485` agrees.
44. `BR:14-20` what to back up, and worktrees are transient — `config/paths.py:50-53`;
    worktrees removed in `application/repair_service.py:366-368`.
45. `BR:31-43` Windows config/data paths and the doubled directory — observed
    identical to `config show --paths`.
46. `BR:45-46` env overrides `AUTOFIX_CONFIG_DIR`/`AUTOFIX_DATA_DIR` —
    `config/paths.py:33-46`.
47. `BR:48-58` WAL behaviour: committed data can sit in `-wal`, copying the main
    file alone can lose recent data, sidecars can appear/disappear — `persistence/database.py:40`;
    observed `autofix.db-wal`/`-shm` existing while a connection was open and gone
    after a clean close.
48. `BR:79-84` the PowerShell `VACUUM INTO` one-liner works — observed: exit 0,
    output `PRAGMA integrity_check` -> `ok`, counts `analysis_runs=4`,
    `artifacts=7`.
49. `BR:86-90` `.backup` works — observed exit 0, valid copy.
50. `BR:99-101` a missing artifact is detectable and degrades evidence: after
    deleting one artifact file, `autofix findings <run> --evidence` printed
    `verified=no` for the findings backed by it.
51. `BR:103-113` cold-copy rules (copy all three files in one batch; sidecars may
    be absent after a clean close) — consistent with `persistence/database.py:40`
    and the observed file lifecycle.
52. `BR:125-133` removing stale `-wal`/`-shm` before replacing the database is the
    correct recovery order and the stated failure mode is real.
53. `BR:163-171` retention defaults come from `StorageConfig` and are configurable —
    `config/schema.py:88-93`.
54. `BR:173-180` `autofix clean` removes AutoFix-owned worktrees and expired
    artifacts, dry-run by default — `cli/commands.py:581-607`,
    `application/lifecycle_service.py:80-116`; observed `DRY RUN` report and
    `--json` document.
55. `BR:182-191` retention enforcement is incomplete; worktrees are removed after
    each attempt — `application/lifecycle_service.py:96-107` deletes every artifact
    past `retention_deadline` with no reference check;
    `application/repair_service.py:366-368`.

### B. FALSE / STALE / UNVERIFIED claims

1. **`OPS:60-62` — FALSE.** "Missing optional tools (Docker, Bandit, Semgrep, ...)
   are reported as **warnings**, not errors."
   - Evidence: `cli/doctor.py:163-167,201` sets `required = scanner in SUPPORTED_SCANNER_IDS`
     (or in `scanners.enabled` minus `scanners.optional`) and emits `status="error"`
     when a required scanner is missing. `scanners/matrix.py:39-45` makes **bandit**
     a matrix scanner.
   - Observed: with the repo's real config (`enabled = ["ruff","bandit","gitleaks","osv","semgrep"]`)
     `doctor` printed `[FAIL]` for Semgrep, Gitleaks and OSV-Scanner and exited **4**.
   - Correction: missing **matrix** scanners (ruff, mypy, bandit, pip-audit,
     detect-secrets) and missing scanners listed in `scanners.enabled` but not in
     `scanners.optional` are `[FAIL]` and make `doctor` exit 4; only Docker,
     unlisted experimental adapters and `scanners.optional` entries are `[WARN]`.

2. **`OPS:64-87` — STALE.** The quoted doctor table is not what the tool prints.
   - Evidence/observed: 12 scanner rows, names carry the id (`Ruff (ruff)`,
     `mypy (mypy)`, `pip-audit (pip-audit)`, `detect-secrets (detect-secrets)`,
     `Regex secrets scanner (secrets-regex)`, `OSV-Scanner (osv-scanner)`, ...);
     each `details` field contains `tier=`, `installed=`, `version=`,
     `required_by_default=`, `required_for_run=`, `requires_network=`,
     `executable=`, `category=` (`cli/doctor.py:182-187`); missing experimental
     scanners are `[WARN]`, missing enabled ones `[FAIL]`.
   - Correction: re-capture the block (or replace it with an abbreviated excerpt
     and state that the table is illustrative).

3. **`OPS:70-86` row label — FALSE.** "State DB (SQLite)" / "<db path>" style.
   - Evidence: `cli/doctor.py:304` names the row `State Database (SQLite WAL)`.
   - Correction: use the exact label.

4. **`OPS:171` — STALE.** `scanners.enabled` default
   `ruff, bandit, gitleaks, osv, semgrep`.
   - Evidence: `config/schema.py:11-20` defaults to
     `SUPPORTED_SCANNER_IDS` (`scanners/matrix.py:39-45`) = `ruff`, `mypy`,
     `bandit`, `pip-audit`, `detect-secrets`; `init_default_config_file()`
     (`config/loader.py:132-152`) writes exactly that list plus `optional = []`.
   - Observed: a fresh `autofix init` in a temp config dir wrote
     `enabled = ["ruff", "mypy", "bandit", "pip-audit", "detect-secrets"]` and
     `optional = []`.
   - Correction: replace the row and add `scanners.optional | [] | Scanners whose
     failure does not fail the run (exit 4)`.

5. **`OPS:179-183` — FALSE / STALE.** The whole `scanners.enabled` caveat
   ("the OSV adapter's registry name is `osv-scanner`, so the default entry `osv`
   matches nothing ... default selects ruff, bandit, gitleaks and semgrep only ...
   `mypy` ... not selected by default").
   - Evidence: `scanners/registry.py:45-51` defines `SCANNER_ALIASES["osv"] = "osv-scanner"`,
     so `osv` resolves; `scanners/registry.py:117-139` + `application/scan_service.py:151-156`
     now raise `ConfigurationError` (exit 2) for unknown ids instead of silently
     dropping them; `mypy` is a default matrix scanner now.
   - Observed: `enabled = ["ruff","bogus"]` -> `Error: Unknown scanner id(s) in
     scanners.enabled: bogus...`, exit 2; the real config's `osv` entry appeared
     as `OSV-Scanner (osv-scanner)` in doctor.
   - Correction: delete the caveat; document alias resolution, the 5-scanner
     matrix default, experimental scanner ids, and the unknown-id -> exit 2 error.

6. **`OPS:230` — FALSE (invalid command).** `autofix scan . --mode report --json`.
   - Observed: `No such option: --json`, exit 2; `--json` is a root-level option
     (`cli/main.py:74-91`).
   - Correction: `autofix --json scan . --mode report`.

7. **`OPS:146-161` (precedence layer 2) — partially FALSE.** It presents
   `--config` as a general CLI override for the user config file.
   - Evidence: `--config/-c` exists only on `config validate`
     (`cli/main.py:229-246`); `scan`, `run`, `doctor`, `status`, etc. always call
     `load_config()` with the default config file path.
   - Correction: say `--config` is available only on `config validate`; other
     commands use `<config_dir>/config.toml` (or `AUTOFIX_CONFIG_DIR`).

8. **`BR:145-156` — FALSE.** "`doctor` re-creates the schema if the database is
   missing or empty (`init_db` is idempotent), so an empty database is a valid but
   useless restore."
   - Evidence: `cli/doctor.py:289-308` only does `sqlite3.connect` +
     `PRAGMA journal_mode=WAL`; it never calls `init_db`/`ensure_schema`
     (`persistence/database.py:88-93,67-85`). Schema creation happens in
     `get_session` -> `ensure_schema` (`persistence/database.py:100`).
   - Observed: `doctor` against a fresh `AUTOFIX_DATA_DIR` created
     `autofix.db` of 4096 bytes with **0 tables**; a following `autofix runs`
     created the 18 tables.
   - Correction: "The schema is created/self-healed by the first DB-backed
     command (`init`, `runs`, `scan`, ...), not by `doctor`; `doctor` only proves
     the file can be opened and is in WAL mode."

9. **`BR:158-161` — partially FALSE / materially incomplete.** "no
   migration/rollback tooling exposed on the CLI beyond SQLAlchemy's `create_all`".
   - Evidence: `persistence/database.py:48-85` `ensure_schema()` also adds missing
     **columns** (`ALTER TABLE ... ADD COLUMN`), not just `create_all`;
     `alembic/env.py:15,24` + `alembic.ini:4` + `config/settings.py:13` show an
     Alembic setup pointed at `sqlite:///./autofix.db` (CWD-relative), which the
     CLI never invokes; 4 migration revisions exist under `alembic/versions/`; the
     real DB has **no `alembic_version` table** (`.tables` on a restored backup).
   - Correction: document `ensure_schema` self-healing, state that Alembic is not
     wired to the CLI/data dir (so `alembic upgrade head` by default targets
     `./autofix.db` in the CWD), and that no schema version is recorded.

10. **`BR:134-139` — FALSE/insufficient.** "Restore the artifacts directory to the
    same relative position".
    - Evidence: `Artifact.path` stores an **absolute** filesystem path
      (`artifacts/registry.py:235-253`, `db/models.py:352-363`), so resolution
      requires the exact original absolute path, not a relative position.
    - Observed: restored a `VACUUM INTO` copy plus a full copy of `artifacts/`
      (6 files present) into a **different** data directory, then ran
      `autofix findings <run> --evidence` -> `verified=no`; and a subsequent
      `doctor` still reported the DB as PASS.
    - Correction: restore to the identical absolute `data_dir` (or rewrite
      `artifacts.path`), and state the consequence explicitly: evidence silently
      degrades to `verified=no` while commands still exit 0.

11. **`BR:60-63` — UNVERIFIED.** ".backup and VACUUM INTO ... safe even with
    concurrent readers and writers."
    - Evidence: both worked in a single-user test; concurrency was not exercised.
    - Extra observed gotcha worth documenting: `VACUUM INTO` to an existing path
      fails (`Error: stepping, output file already exists`, exit 1).

12. **`BR:145-152` — incomplete (not false).** The verification step lists only
    `doctor`, `runs`, `status`, `findings`; it never validates artifact checksums,
    which spec 13.3 explicitly requires ("backups can be restored and artifact
    checksums validate").
    - Available surface: `autofix findings <run> --evidence` prints
      `verified=yes|no` per evidence row (`cli/commands.py:271-295`,
      `application/export_service.py:151-205`); the command exits 0 even when
      evidence does not verify, so the operator must read the rows.

13. **`BR:31-39` — UNVERIFIED.** Linux/macOS default paths.
    - The values are consistent with `platformdirs` semantics (author is only used
      on Windows) but cannot be executed on this Windows host; only Windows values
      were observed. The document already says so — keep that caveat.

14. **`BR:27-29,115-152` — incomplete coverage.** Restore instructions are POSIX
    only (`rm -f`, `cp`, `cp -r`); there is no PowerShell equivalent for the
    restore half, although the product's verified platform is Windows.

15. **`OPS:257-259` — cross-document staleness (spec 13.3).** It delegates
    "which commands are not fully implemented" to `docs/cli-reference.md`, whose
    behaviour-gap table (`cli-reference.md:496`) still asserts "scan: Default
    `scanners.enabled` silently omits `osv-scanner` and others" — no longer true
    (alias + hard error). Fixing `operations.md` without `cli-reference.md` would
    leave the docs contradicting each other.

### C. Content the spec requires that these two docs do not yet contain

Mapped to the authoritative spec (`autofix_os_terminal_production_spec.md`):

- **8.1** (documented backup/restore *and* schema migrations): a migration section
  covering `ensure_schema()` startup self-heal (create tables + `ALTER TABLE ADD
  COLUMN`), the fact that Alembic exists but is not invoked by the CLI, and that
  no schema version is recorded (no `alembic_version` row). Currently absent.
- **8.3** `autofix db check` "or equivalent doctor functionality": state
  explicitly that `doctor` performs no schema, integrity or foreign-key check
  (`cli/doctor.py:289-308` only opens the DB and reads `journal_mode`), and that
  `PRAGMA integrity_check` / `PRAGMA foreign_key_check` are manual substitutes.
  Also add a **tested** restore path (spec 13.3/17); today the restore section is
  untested prose and is wrong about artifact paths.
- **8.3** `autofix clean` must not delete referenced artifacts: the docs mention
  "incomplete enforcement" but not the operative consequence — `clean
  --no-dry-run` deletes **every** artifact past `retention_deadline` with no
  reference check (`application/lifecycle_service.py:96-107`), so it can delete
  artifacts still referenced by findings/evidence/audit rows.
- **8.4** Export a run bundle with a manifest and checksums: `ArtifactRegistry.export_bundle`
  exists (`artifacts/registry.py:376-408`) but **no CLI command exposes it**
  (no call sites anywhere in `src/`). The docs must state this is not exposed
  rather than omit it; this is exactly the "no placeholder described as
  implemented" boundary in reverse.
- **8.4** Retention by artifact category: only two global settings exist
  (`artifact_retention_days`, `audit_retention_days`); no per-category control.
  Say so, and note the `retention_deadline` is written per artifact at save time.
- **8.4** Checksums for patches/scan results/logs/reports: document that raw
  scanner envelopes (`scanner_raw_<id>`), verified patch diffs (`verified_patch`)
  and evidence rows carry `checksum_sha256`, and how to validate them after a
  restore (`findings --evidence`; `verified` is not an exit-code failure).
- **13.3** "Backups can be restored and artifact checksums validate": add the
  checksum-validation step to the restore verification list.
- **13.3** "documentation matches actual commands and behavior": refresh the
  doctor sample, the defaults table, the `osv` caveat, the `scan ... --json`
  invocation, and the `db check` wording.
- **14.3** "Document upgrade, state migration, rollback and backup restore":
  add an upgrade/rollback section (no downgrade path; restore-from-backup is the
  only rollback; `ensure_schema` is forward-only; Alembic unused).
- **15 Phase 7 acceptance** ("recover from a failed run using the terminal
  alone"): a short operator runbook for an interrupted/failed run (`status`,
  `logs`, `resume`, `cancel`, `clean`) — the commands are named but no procedure.
- **17** ("Documentation lists ... recovery procedures"; "backup restore has been
  exercised"): the docs should state which recovery procedure was actually
  exercised and with what result; currently there is no test record.
- **19.5** (never claim untested capability): mark the concurrent-backup claim as
  untested, and the Linux/macOS path table as inferred (the doc already flags the
  latter — keep it).

### D. Overclaims, underclaims, and what could not be verified

Overclaims:
- `BR:60-63` asserts concurrent-safe backups without a concurrency test.
- `BR:145-156` asserts `doctor` repairs the schema; it does not.
- `BR:134-139` prescribes a restore layout ("same relative position") that
  demonstrably breaks artifact verification.
- `OPS:64-87` presents a stale capture as "captured from a real run" — accurate
  when written, wrong now, which violates 13.3.

Underclaims (real capability the docs hide):
- Artifact checksum verification is already reachable from the CLI via
  `autofix findings <run> --evidence` (`verified=yes|no`) and from reports
  (`export_service.resolve_evidence`); both docs imply only manual `PRAGMA
  integrity_check` exists.
- `ensure_schema()` self-heal is not mentioned anywhere, although it is the only
  upgrade mechanism users actually have.
- Missing-required-scanner behaviour (doctor `[FAIL]`, exit 4; scan exit 4) is not
  explained; `OPS:274-278` still frames a missing scanner as a mere warning to
  silence.
- `scanners.optional` is not documented at all.
- Unknown scanner id -> configuration error (exit 2) is not documented.

Could not verify:
- Linux/macOS `platformdirs` output (Windows-only host).
- Backup under concurrent writers; `.backup` vs `VACUUM INTO` lock behaviour.
- Restore of a DB produced by a different schema version, and any Alembic
  upgrade path (no `alembic_version` exists, and the CLI never invokes Alembic).
- POSIX restore commands (`rm`/`cp`) as written.
- Whether any external user has exercised the documented restore path.

### E. Evidence appendix (commands actually executed)

```
cd C:\Users\himan\Downloads\repair
$env:PYTHONPATH="src"

python -m autofix_os.cli.main --help                 # exit 0; no backup/restore/db commands
python -m autofix_os.cli.main version                # "AutoFix OS version 0.1.0"; exit 0
python -m autofix_os.cli.main config show --paths    # exact table in OPS:109-121
python -m autofix_os.cli.main doctor                 # exit 4; 12 scanner rows; [FAIL] semgrep/gitleaks/osv-scanner
python -m autofix_os.cli.main --json doctor          # with fresh matrix config: exit 0, 12 rows, 5 ok + 7 ok/warn
python -m autofix_os.cli.main clean --help           # --dry-run/--no-dry-run, default dry-run

# scratch state (never touched the developer's data dir)
$env:AUTOFIX_CONFIG_DIR="$env:TEMP\afos-verify\cfg"
$env:AUTOFIX_DATA_DIR="$env:TEMP\afos-verify\data"
python -m autofix_os.cli.main init                   # enabled = ["ruff","mypy","bandit","pip-audit","detect-secrets"]
python -m autofix_os.cli.main --json scan <repo>     # exit 3; status incomplete; absolute artifact paths
python -m autofix_os.cli.main findings <run> --evidence   # verified=yes / verified=no after deleting an artifact
python -m autofix_os.cli.main scan <repo> --json     # "No such option: --json", exit 2
# exit-code matrix: required-missing semgrep -> 4; semgrep optional -> 0 incomplete;
# unknown id -> 2; high finding + required-missing semgrep -> 3 (3 beats 4)

# backup/restore exercises
sqlite3 <data>\autofix.db "VACUUM INTO '<dest>/autofix.db'"   # exit 0; integrity_check ok; 4 runs / 7 artifacts
sqlite3 <data>\autofix.db ".backup '<dest>/autofix-copy.db'"   # exit 0
sqlite3 <data>\autofix.db "VACUUM INTO '<existing>'"           # exit 1 "output file already exists"
# restore into a different data dir + renamed original:
#   runs -> 4 prior runs listed; findings <run> --evidence -> verified=no (all artifacts present on disk)
# doctor against empty AUTOFIX_DATA_DIR:
#   autofix.db = 4096 bytes, tables = []; then `autofix runs` -> 18 tables created.
```

## Round 2

Re-verification of the edited documents. Snapshots audited: operations.md
27,304 bytes, mtime 2026-10-19 06:09:13 (SHA-256 D4BEA0EC...); backup-restore.md
13,410 bytes, mtime 06:07:11 (SHA-256 CB009ABE...). operations.md was re-edited at
06:09 while this audit was running (the example-caption fix); the final snapshot
was re-read and reconciled. Both files were re-read from disk in full; nothing
below relies on the author's summary. All
CLI runs used scratch state under `%TEMP%\afos-r2` (`AUTOFIX_CONFIG_DIR` /
`AUTOFIX_DATA_DIR`), except read-only `doctor`/`sqlite3` inspection of the real
state directory. The verifier edited only this file.

Summary: **all Round 1 findings are substantively fixed** (the one Round 1
leftover is the out-of-scope `cli-reference.md:496` row, see I). Round 2 found
**5 new wording/evidence defects** (N1-N4 and N6 below); N5 - the "verbatim"
caption - was fixed by the Lead at 06:09 and re-verified. Four minor
imprecisions remain (N7-N11). Documentation gate: **FAIL** until N1-N4 and N6
are corrected; the fixes are wording-only.

Line numbers cited in sections F and G were taken from the 06:06 revision; the
06:09 change adds one line inside ops:116-119, so references at or after
ops:116 are one line lower in the current file. Defect references in H are
corrected to the current (06:09) snapshot.

### F. Per-claim verdicts (Lead's Round 2 checklist)

| # | Claim (doc:line) | Verdict | Evidence |
|---|---|---|---|
| 1a | `scanners.enabled` default = 5 matrix ids (ops:76-78, 243) | TRUE | `config/schema.py:11-20` -> `scanners/matrix.py:39-45`; fresh `init` wrote exactly `["ruff","mypy","bandit","pip-audit","detect-secrets"]` + `optional = []` (`config/loader.py:132-152`), observed |
| 1b | `scanners.optional` documented with "never sets exit 4" (ops:244, 269-270) | TRUE | `config/schema.py:21-23`; `scan_service.py:275,368-369,439-440`. Observed: bandit required+bogus binary -> exit 4; same with `optional = ["bandit"]` -> exit 0, status `incomplete`, `clean=false` |
| 1c | unknown scanner id -> exit 2 (ops:255-259) | TRUE | `scan_service.py:151-156`; observed `Error: Unknown scanner id(s)...`, exit 2. Empty list also exit 2 (`scan_service.py:157-161`; observed) |
| 1d | aliases listed correctly (ops:260-263) | TRUE | `scanners/registry.py:45-51` - all five match exactly (`osv`, `detect_secrets`, `pip_audit`, `secrets`, `gitleaks-scan`) |
| 1e | legacy config caveat: old list not rewritten, can cause `[FAIL]`/exit 4 (ops:79-80, 271-276) | TRUE | `config/loader.py:129-131`; real `%LOCALAPPDATA%` config still holds the old list; observed `doctor` exit 4 with `[FAIL]` for semgrep/gitleaks/osv-scanner. `init --force` regenerated the default (observed) |
| 2a | required = matrix OR (enabled and not optional); missing required = error/exit 4; others warning (ops:99-112) | TRUE | `cli/doctor.py:148-167,201`; observed 12 rows, exit 4 with matrix/old-config failures, exit 0 with fresh config |
| 2b | exact storage row label "State Database (SQLite WAL)" (ops:140, 156) | TRUE | `cli/doctor.py:304`; observed |
| 2c | example table statuses/messages match a real run (ops:116-143) | TRUE (after the 06:09 caption fix; see N5) | observed JSON: 12 scanner rows, Docker, Git, LLM match exactly; the caption now allows `...` path elisions and `<account>`. Residual: `<user>`/`<db path>` placeholders at ops:140-141 are not named in the caption |
| 2d | note explaining `[FAIL]` for semgrep/gitleaks/osv-scanner is accurate (ops:146-151) | TRUE | `cli/doctor.py:149-167`; the live config is the old 5-id list, so those three are `required_for_run=True`. Fresh default config on the same host -> all three `warning`, exit 0 (observed) |
| 3a | exit 3 takes precedence over 4 (ops:298-300, 486-487) | TRUE | `scan_service.py:488-493`; observed: high finding + required-missing scanner -> exit 3, `status=incomplete`, `scanners_not_run=[semgrep]` |
| 3b | `status`/`clean` semantics (ops:312-318) | TRUE | `scan_service.py:484-495`. Observed: 6 medium findings -> exit 0, `clean=false`; optional scanner gap -> `status=incomplete`, `clean=false` |
| 3c | `--json` is root-level; invalid example fixed (ops:161-162, 389, 500-502) | TRUE | `cli/main.py:74-91`; observed `scan ... --json` -> "No such option: --json" exit 2; `--json scan ...` works |
| 4 | `-c/--config` only on `config validate` (ops:212-214) | TRUE | `cli/main.py:229-246`; no global/other `--config` option in `--help` |
| 5a | `.[dev,scanners]` and `.[phase2]` exist (ops:32-38) | TRUE | `pyproject.toml:54-75` (`scanners` extra = bandit, pip-audit, detect-secrets; `phase2 = autofix-os[dev,scanners]`) |
| 5b | "only ruff and mypy are Python packages" among matrix (ops:28-30) | IMPRECISE - see N7 | bandit/pip-audit/detect-secrets are PyPI packages with console-script entry points; the operative claim (not installed by `.[dev]`) is true |
| 6a | `ensure_schema` additive/forward-only/idempotent (ops:335-341) | TRUE | `persistence/database.py:48-85` (`create_all` + `ALTER TABLE ... ADD COLUMN`); never drops/rewrites |
| 6b | `doctor` does NOT create the schema (ops:343-346, backup:189-194) | TRUE | `cli/doctor.py:289-308` opens the file + `PRAGMA journal_mode` only. Observed: fresh `AUTOFIX_DATA_DIR` -> `autofix.db` 4096 B, tables `[]`, doctor exit 0; then `runs` -> 18 tables |
| 6c | Alembic unwired; `AUTOFIX_DATABASE_URL`; default `sqlite:///./autofix.db`; no `alembic_version` (ops:348-354) | TRUE for the facts, but the runnable recipe fails - see N2 | `alembic/env.py:15,24`, `config/settings.py:9,13`, `alembic.ini:4`; real DB has 18 tables and no `alembic_version`; 4 revisions in `alembic/versions/`; env-var override demonstrably took effect |
| 6d | rollback = restore only; no `autofix db` group (ops:366-368) | TRUE | `--help` has no `db`; no downgrade path in CLI |
| 7a | `resume` only flips status + writes `run_resumed` (ops:438-440) | TRUE | `application/lifecycle_service.py:62-78` (no re-execution; returns early if completed) |
| 7b | no startup sweep; nothing reclaims leases (ops:444-448) | TRUE | grep found no interrupted-run reconciliation; `orchestration/leases.py:1-19` exists with zero call sites |
| 7c | `cancel` settles run/tasks/attempts; cannot interrupt another process (ops:441-443) | TRUE | `application/lifecycle_service.py:32-60`; no subprocess registry |
| 8 | Phase 7 scope table: SBOM, packaging, load tests, sandbox isolation, benchmark, db check, run-bundle, per-category retention all NOT done and not claimed (ops:549-560) | TRUE | no load/soak/benchmark tests found; `sbom` only as keyword + OSV capability tag (see N8); broker outside execution path; `export_bundle` has zero call sites (`artifacts/registry.py:376-408`); only two retention settings |
| 9 | absolute-path restore is now the documented procedure (backup:137-141, 179-181; ops:518-523) | TRUE | `artifacts/registry.py:235-253`, `db/models.py:359`; Round 1 reproduction: 6 artifact files present, `findings --evidence` -> `verified=no` |
| 10 | `doctor` alone is not a restore/schema check (backup:198-199) | TRUE | `cli/doctor.py:289-308` |
| 11 | Verify-restore section: `PRAGMA integrity_check`, `foreign_key_check`, `findings --evidence`, `report --format json` `evidence_artifacts[].verified` (backup:196-225) | TRUE | ran all four: pragmas exit 0; report JSON keys include `evidence_artifacts` with `checksum_sha256`, `verified`, `path`; deleting an artifact flipped `verified` to `false` |
| 12 | `VACUUM INTO` "output file already exists" gotcha (backup:71-73) | TRUE, but the sentence over-generalises - see N3 | observed exit 1 with that exact message |
| 13 | concurrency claim marked untested (backup:74-76, 322) | TRUE | statement is an explicit non-claim |
| 14 | `clean` missing reference check stated (backup:273-279) | TRUE | `application/lifecycle_service.py:96-107` (deletes every expired artifact, no reference query) |
| 15 | PowerShell restore commands added (backup:156-177) | TRUE (minor: snippets reuse `$data`/`$dest` from earlier blocks) | commands match the POSIX steps |
| 16 | "What was actually exercised" truthful (backup:307-323) | MOSTLY TRUE; the "real state database" wording is unsubstantiated - see N4 | Round 1 exercises were on `%TEMP%` scratch state; no `autofix-backup-*` directory exists under the profile; real DB mtime (05:44) equals the doctor touch, not a restore |
| 17 | All relative links/anchors resolve (see G) | TRUE | every target file/heading exists |

### G. Link and anchor verification

| Link (doc:line) | Target | Verdict |
|---|---|---|
| ops:13, 542; backup:17 | `docs/testing/phase7_docs_verification.md` | resolves (this file) |
| ops:22, 269, 564 | `docs/supported-matrix.md` | resolves |
| ops:80, 493 | `#scanner-selection` | heading "### Scanner selection" (ops:253) |
| ops:155 | `architecture.md#2-there-is-no-real-llm-provider` | heading at `architecture.md:129` |
| ops:160 | `#upgrade-schema-migration-and-rollback` | heading "## Upgrade, schema migration and rollback" (ops:329) |
| ops:513 | `architecture.md#3-github-publish-has-no-side-effect` | heading at `architecture.md:145` |
| ops:508 | `cli-reference.md#verify` | heading "### `verify`" at `cli-reference.md:297` |
| ops:196, 369, 524, 534; backup:8 | `backup-restore.md` / `cli-reference.md` | resolve |
| ops:563 | `../CHANGELOG.md` | resolves; the "Known gaps and limitations" list is at `CHANGELOG.md:44` |
| backup:119 | `#verify-a-restore` | heading "## Verify a restore" (backup:196) |
| backup:121 | `#restore` | heading "## Restore" (backup:135) |
| backup:194, 235 | `operations.md#upgrade-schema-migration-and-rollback` | heading exists (ops:329) |

No broken relative link or anchor was found.

### H. New inaccuracies introduced in the rewrite

**Defects found in the edited text (N5 was fixed by the Lead at 06:09 and is retained as a record):**

**N1 - `docs/operations.md:466-471` (FALSE remedy).** The troubleshooting text
says: "Install it, or remove it from `scanners.enabled` (or add it to
`scanners.optional` ...)". For a **matrix** scanner this does not clear the
`[FAIL]`/exit 4, because `doctor` computes
`required = required_by_default or in configured_required`
(`cli/doctor.py:166-167`) and `required_by_default` is matrix membership,
independent of `scanners.enabled`.
*Observed:* config with `enabled = ["ruff"]`, `optional = ["bandit"]`,
`[scanners.tool_paths] bandit = "no-such-bandit-binary"` -> `Bandit (bandit)`
status `error`, `required_for_run=True`, doctor exit 4.
(The same remedies *do* work for a non-matrix, enabled scanner: `semgrep`
optional + bogus path -> `warning`, exit 0 - observed.)
*Corrected wording:* "Install it. Removing it from `scanners.enabled` or adding
it to `scanners.optional` silences the *scan* exit 4 for that scanner, but a
validated-matrix scanner stays `required_by_default` in `doctor`, so `doctor`
keeps printing `[FAIL]` and exiting 4 until the binary is installed."

**N2 - `docs/operations.md:349-365` (command presented as runnable, but it
fails on the database it targets).** Lines 357-360 give
`AUTOFIX_DATABASE_URL="sqlite:///<data_dir>/autofix.db" alembic upgrade head`
"to run Alembic deliberately against the real state database", and 362-365 call
it "a from-scratch replay". On an application-created database the initial
revision dies because the tables already exist:
`sqlite3.OperationalError: table repositories already exists`, exit 1
(observed on a copy of a CLI-created DB). It only succeeds on an empty
database: `alembic upgrade head` -> revision `a7c41f0be2d9`, 19 tables, exit 0
(observed). As written, a reader following the doc will fail and may believe
their state is damaged.
*Corrected wording:* "On an existing application-created database this
command fails with `sqlite3.OperationalError: table repositories already
exists` (exit 1) because the first revision re-creates tables that
`ensure_schema` already created. Only an empty database initialises cleanly
(revision `a7c41f0be2d9`, 19 tables). Do not run it against live state; the
self-healing path is the supported one."

**N3 - `docs/backup-restore.md:71-76` (over-generalised destination rule).**
"The destination path **must not already exist**: `VACUUM INTO` fails ..." reads
as applying to both tools. `.backup` **overwrites** an existing destination:
observed exit 0 when re-running
`sqlite3 <db> ".backup '<dest>/copy1.db'"` against an existing file.
*Corrected wording:* "For `VACUUM INTO` the destination must not already exist
(it fails with `output file already exists`); `.backup` overwrites an existing
file."

**N4 - `docs/backup-restore.md:14-15` (unsubstantiated provenance claim).**
"`VACUUM INTO` and `.backup` were both run against the real state database, a
full restore was performed". No evidence of a real-state exercise survives: no
`autofix-backup-*` directory exists under the profile or `%TEMP%`, and the live
DB mtime (05:44:32) matches the `doctor` open, not a restore. The reproduced
evidence in this project (Round 1) used a scratch copy. This is exactly the
"never claim untested capability" boundary (spec 19.5).
*Corrected wording:* "...were run against a **copy of** the state database
(`AUTOFIX_DATA_DIR` under `%TEMP%`), a full restore was performed into a
scratch directory, and the failure modes are reproduced."

**N5 - `docs/operations.md:116-119` (overclaim; FIXED at 06:09).** The 06:06
revision said "`status` and `message` are verbatim", while the table elided the
Python path, shortened the GitHub message and used path placeholders. The
current text says `status` is verbatim and `message` is verbatim "except where
elided with `...` (filesystem paths) or replaced by `<account>`", and the
GitHub row (ops:139) now reads `[check] Logged in to github.com account
<account> (keyring)`. Re-verified against the live `doctor` JSON: accurate.
Residual nit: the `<user>` and `<db path>` placeholders at ops:140-141 are not
named in the caption; add "or `<user>`/`<db path>` placeholders" for
completeness.

**N6 - `docs/operations.md:429` (false description of `status`).** The comment
`# summary, counters, error summary` does not match the command: `status` prints
only run id, status, mode, base commit SHA and finding count
(`cli/commands.py:125-155`; observed JSON keys: `run_id`, `status`,
`base_commit_sha`, `mode`, `started_at`, `finished_at`, `findings_count`; no
`error_summary`, no counters).
*Corrected wording:* `# status, mode, base SHA, finding count`.

**Recommended wording fixes (imprecise, not misleading in operation):**

**N7 - `ops:28-30`.** "only ruff and mypy are Python packages": bandit,
pip-audit and detect-secrets are also PyPI packages distributed with console
scripts; what is true is that `.[dev]` does not install them. Prefer: "are
installed as separate PyPI tools through the `scanners` extra; `.[dev]` alone
installs only ruff and mypy".
**N8 - `ops:554`.** "`sbom` is a project keyword only": it is also a capability
tag on the OSV adapter (`scanners/osv_adapter.py:49`). No SBOM artifact is
produced either way - the status cell stays correct.
**N9 - `backup:218-219`.** "one line per stored artifact": `findings
--evidence` prints one line per **evidence row**, so the same artifact repeats
for findings that share it.
**N10 - `ops:308-311`.** "exits `0`, not `4`" for `unsupported`/`skipped` runs
remains true only when no finding breaches the threshold; a high finding still
yields exit 3. The precedence is stated at ops:299-301 and ops:487-488, so this
is a residual imprecision rather than a false instruction.
**N11 (minor usability, no factual error) - `backup:156-177`.** The PowerShell
step 4 snippet depends on `$data` (step 3) and `$dest` (backup step); running
step 4 alone fails with undefined variables.

### I. Round 1 residual (out of Phase 7 scope)

`docs/cli-reference.md:496` still asserts "`scan` | Default `scanners.enabled`
silently omits `osv-scanner` and others", which the rewritten
`operations.md:253-276` now contradicts (aliases resolve; defaults are the
5-id matrix; unknown ids are an error). The two edited docs are consistent
with the code; the cross-reference partner is not. Fixing it is a one-line
change in `cli-reference.md`, outside the declared Phase 7 write scope.

### J. Documentation gate verdict

**FAIL** - not because of missing content (every Round 1 requirement is now
covered) but because five statements are still false or unsubstantiated:
N1 (wrong doctor remedy), N2 (Alembic command fails on its target), N3
(`.backup` destination rule), N4 ("real state database" provenance), N6
(`status` output description). All are wording-level fixes; N1/N2 are the two
that would actively mislead an operator.

Everything else in the two documents was verified TRUE: scanner defaults,
matrix/optional semantics, alias table, legacy-config behaviour, doctor exit
semantics and row label, exit-code precedence, `status`/`clean` semantics,
root-level `--json`, config-validate-only `-c`, install extras, ensure_schema /
doctor-no-schema, the unwired-Alembic and rollback story, the recovery
runbook's honest limits, the Phase 7 scope table, and the backup/restore
procedure including the absolute-path failure, checksum verification via
`findings --evidence` / `report --format json`, and the `clean` reference-check
gap. After N1-N4 and N6 are corrected, the gate should be re-run as Round 2b
with a targeted re-read of those lines plus a re-run of the N1/N2 commands.

## Round 2b

Re-verification of the Round 2 fixes, from disk. Snapshots audited:
operations.md 27,912 bytes / 2026-10-19 06:24:14 (SHA-256 860BB17C...);
backup-restore.md 13,716 bytes / 06:24:14 (SHA-256 AF942143...). No shared task
existed for this round (`team_task_list` returned no pending tasks), so the work
is recorded here only. Scratch state under `%TEMP%\afos-r2b`; the live state
directory was never written (its mtime stayed 05:44:32 throughout).

Summary: **10 of the 11 requested fixes are correct and complete**. One
leftover contradiction remains in the Alembic section (`operations.md:358-359`),
so the gate is **FAIL** pending a one-line edit. Nothing else regressed.

### K. Per-claim verdicts (Round 2b)

| # | Fix (doc:line) | Verdict | Evidence |
|---|---|---|---|
| N1 | doctor remedy now says matrix scanners stay required (ops:473-480) | TRUE | Re-ran the exact experiment: `enabled=["ruff"]`, `optional=["bandit"]`, `tool_paths.bandit="no-such-bandit-binary"` -> `Bandit (bandit)` status `error`, `required_for_run=True`, doctor exit 4. Non-matrix control: `semgrep` optional + bogus path -> `warning`, exit 0. Matches `cli/doctor.py:166-167` |
| N2 | Alembic failure documented (ops:366-372) | TRUE (the failure text) | Re-ran on a COPY of a CLI-created DB: 18 tables before, `alembic upgrade head` -> `sqlite3.OperationalError: table repositories already exists`, exit 1. Empty DB -> exit 0, `alembic_version = a7c41f0be2d9`, 19 tables. Live DB untouched |
| N2a | Lead-in sentence (ops:358-359) | **FALSE — remaining defect** | L358-359 still says "To run Alembic deliberately against the real state database:", while L370 says "Do **not** point it at live state" and the command demonstrably fails there. Internal contradiction; see the fix below |
| N3 | `.backup` vs `VACUUM INTO` destination rule (backup:72-78) | TRUE | Re-ran: `.backup` to an existing destination -> exit 0 twice; `VACUUM INTO` to the existing file -> exit 1 "output file already exists" |
| N4 | provenance now "copy of the state database ... live state not modified" (backup:12-20) | TRUE | Matches the exercised evidence (scratch `AUTOFIX_DATA_DIR` under `%TEMP%`, restore into a scratch dir); live DB mtime 05:44:32, unchanged by this round |
| N5 | caption names `...`, `<account>`, `<user>`, `<db path>` (ops:117-121; rows 141-143) | TRUE | Re-ran `--json doctor` on the real config: messages are `Python 3.11.9 (C:\...\python.exe)`, `(check) Logged in to github.com account KUNDURUHIMANEESHREDDY (keyring)`, absolute storage path; the table's placeholders/elisions match the caption |
| N6 | runbook comment `# status, mode, base SHA, finding count` (ops:436) | TRUE | `status` prints exactly run id, status, mode, base SHA, finding count (`commands.py:125-155`; observed) |
| N7 | install wording (ops:28-31) | TRUE | `pyproject.toml:54-61` dev = pytest, pytest-asyncio, ruff, mypy, httpx; `scanners` extra = bandit, pip-audit, detect-secrets (lines 67-71). Statement matches |
| N8 | SBOM row (ops:563) | TRUE | No `sbom` command in `--help`; no SBOM generator in `src/` (only the `sbom` keyword and the OSV `sbom` capability tag, which is not generation) |
| N9 | `findings --evidence` per evidence row (backup:221-225) | TRUE | Observed line format `- scanner=... rule=... artifact=... checksum=... verified=yes`; same artifact repeats across findings that share it |
| N10 | unsupported/skipped nuance (ops:310-315) | TRUE | `scan_service.py:423-441,488-495`; observed unsupported -> exit 0 (unless a threshold breach, which yields 3) |
| N11 | PowerShell restore defines `$data` and `$dest` (backup:160-165) | TRUE for step 3 | Both variables are defined before use. Residual nit: step 4 (backup:177-180) still reuses `$data`/`$dest` from step 3, so it is not self-contained if run alone. Not gate-blocking |

### L. Remaining defect (exact line and corrected wording)

**R2b-1 - `docs/operations.md:358-359` (contradiction).** Current text:

> `sqlite:///./autofix.db` - **not** the platformdirs data directory. To run
> Alembic deliberately against the real state database:

This directly contradicts the fixed paragraph below it (ops:370: "Do **not**
point it at live state") and the observed behaviour (the command fails on an
application-created database; only an empty one initialises). A reader following
the lead-in would point Alembic at live state - the exact action the next
paragraph forbids.

*Corrected wording:*

> `sqlite:///./autofix.db` - **not** the platformdirs data directory. To run
> Alembic deliberately, point it at a **copy** of the state database (never
> live state) - and note that only an empty database initialises cleanly:

and, for the comment inside the command block (ops:362):

> `# Point at a COPY of the db_path printed by `autofix config show --paths`.`

### M. Links and anchors (re-checked)

All still resolve after the edits: `testing/phase7_docs_verification.md`
(ops:13, ops:551, backup:18); `supported-matrix.md` (ops:22, ops:271, ops:573);
`#scanner-selection` -> heading ops:256; `architecture.md#2-there-is-no-real-llm-provider`
(heading at architecture.md:129); `#upgrade-schema-migration-and-rollback` ->
heading ops:334; `architecture.md#3-github-publish-has-no-side-effect`
(architecture.md:145); `cli-reference.md#verify` (heading at cli-reference.md:297);
`backup-restore.md` / `cli-reference.md` plain links; `../CHANGELOG.md` (exists,
known-gaps list at CHANGELOG.md:44); backup `#verify-a-restore` -> heading
backup:199; `#restore` -> heading backup:137; `operations.md#upgrade-schema-migration-and-rollback`
from backup:197, 239. No broken link or anchor found.

### N. Documentation gate verdict (Round 2b)

**FAIL** - exactly one line is still wrong: `operations.md:358-359` invites
pointing Alembic at "the real state database" while the same section, and the
verified behaviour, forbid it. Every other requested fix (N1-N11) is correct and
was re-verified against code and the CLI. After the two-line edit in section L
is applied, the documentation gate is **PASS**; no further re-run of the
experiments is needed (the corrected wording matches the already-verified
behaviour).

## Round 2c

Final confirmation read of the current revision: operations.md 28,019 bytes /
2026-10-19 06:29:31 (SHA-256 `650C8D9C…`) and backup-restore.md 13,759 bytes /
06:29:45 (SHA-256 `E152FE27…`). The three corrected spots were re-read from
disk: (1) operations.md:358-360 now reads "`sqlite:///./autofix.db` - **not**
the platformdirs data directory. To run Alembic deliberately, point it at a
**copy** of the state database (never live state) - and note that only an empty
database initialises cleanly:", which is consistent with the verified behaviour
and with operations.md:371 ("Do **not** point it at live state"); the stale
phrase "against the real state database" no longer occurs anywhere in either
document. (2) operations.md:363 now reads "`# Point at a COPY of the db_path
printed by `autofix config show --paths`.`", matching the corrected lead-in.
(3) backup-restore.md:177-181 now carries "`# Same $data and $dest as step 3
above.`" before the step-4 PowerShell commands, closing the N11 nit. A
spot-check of the previously verified text (N1 ops:477, N5 ops:119, N6 ops:437,
N7 ops:28-31, N8 ops:564, N10 ops:313, N3 backup:73, N4 backup:14-16, N9
backup:222, N11 backup:178) found all of it intact, and the anchors
`#scanner-selection` (operations.md:256), `#upgrade-schema-migration-and-rollback`
(operations.md:334), `#restore` (backup-restore.md:137) and `#verify-a-restore`
(backup-restore.md:200) still exist; therefore no other content changed in the
two edited files. **Documentation gate: PASS** for this revision. Residual,
out-of-scope item unchanged: `docs/cli-reference.md:496` still asserts that
"Default `scanners.enabled` silently omits `osv-scanner` and others", which
operations.md:256-277 contradicts; that file was outside the Phase 7 write
scope and is the only remaining cross-document inconsistency.
