# Backup and restore

CodeMend keeps all durable state in a local **SQLite** database plus an
artifact directory. There is no server, so backup and restore are local file
operations - now with built-in, verified commands.

## Commands

```bash
# Write a consistent, checksummed bundle to a new or empty directory.
codemend backup create <BACKUP_DIR>

# Verify the bundle, then replace live state. --force is required when the live
# database holds data or the artifact directory is non-empty.
codemend backup restore <BACKUP_DIR> [--force]

# SQLite integrity, foreign keys, WAL mode, and artifact-checksum report.
codemend db check
codemend --json db check          # JSON on stdout
codemend db check --json          # same, command-local flag
```

JSON output goes to **stdout**; human diagnostics go to **stderr**. Exit codes
are stable:

| Command | Exit | Meaning |
|---|---:|---|
| `backup create` | `0` | Bundle written and its snapshot passed `PRAGMA integrity_check` |
| | `2` | State database missing, or destination exists and is not empty |
| | `1` | Unexpected failure |
| `backup restore` | `0` | Bundle verified and live state replaced |
| | `2` | No `manifest.json`, or live state exists and `--force` was not passed |
| | `4` | A checksum, size, `integrity_check`, or `foreign_key_check` failed; live state untouched |
| | `1` | Swap failed, or the swap *and* its automatic rollback failed |
| `db check` | `0` | Every check passed |
| | `4` | Any check failed (including a missing database) |
| | `1` | Unexpected failure |

Use the global `--json` **before** the command (`autofix --json backup create
PATH`), or the `--json` flag that `db check` also accepts after the command.

## What to back up

| Item | Default location | Notes |
|---|---|---|
| SQLite state database | `<data_dir>/autofix.db` | Runs, findings, repairs, patches, audit events |
| SQLite WAL sidecars | `<data_dir>/autofix.db-wal`, `-shm` | Transient; the backup command snapshots through SQLite instead of copying them |
| Artifacts | `<data_dir>/artifacts/` | Raw scanner output and verified patch diffs; the database stores each path **and** a SHA-256 |
| User config | `<config_file>` | `config.toml`; contains no credentials in the default install. **Not included in a bundle** |
| Worktrees | `<data_dir>/worktrees/` | **Transient.** Do not back these up |

`codemend backup create` captures the database and artifact files only. Copy the
config file yourself if it matters to you (`codemend config show --paths` prints
its location); the bundle manifest records the source `data_dir`/`db_path` but
not the config.

## Where the paths are

Resolve the real paths on the machine you are backing up - they are generated
by `platformdirs` and can be overridden:

```bash
codemend config show --paths
```

Typical defaults (application name `AutoFixOS`, author `AutoFixOS`). **Confirm
with the command above before relying on them**; only the Windows values were
directly observed.

| Platform | Config file | Data dir / DB |
|---|---|---|
| Windows | `%LOCALAPPDATA%\AutoFixOS\AutoFixOS\config.toml` | `%LOCALAPPDATA%\AutoFixOS\AutoFixOS\autofix.db` |
| Linux | `~/.config/AutoFixOS/config.toml` | `~/.local/share/AutoFixOS/autofix.db` |
| macOS | `~/Library/Application Support/AutoFixOS/config.toml` | `~/Library/Application Support/AutoFixOS/autofix.db` |

On Windows the config and data directories are the same and the application
name is doubled (`AutoFixOS\AutoFixOS`) because `platformdirs` appends the
author.

Environment overrides (`config/paths.py`): `AUTOFIX_CONFIG_DIR` and
`AUTOFIX_DATA_DIR`. If they are set, the commands operate on those locations.

## The WAL detail that breaks naive copies

`persistence/database.py` enables `PRAGMA journal_mode=WAL`. In WAL mode:

- committed data can live in `autofix.db-wal`, not yet in `autofix.db`;
- copying `autofix.db` alone can therefore lose recent runs and findings;
- copying the three files at slightly different moments can produce an
  inconsistent snapshot.

`codemend backup create` avoids all three problems: it opens the live database
and runs SQLite's `VACUUM INTO <bundle>/autofix.db`, which produces one
consistent database file from a single read transaction. The resulting snapshot
is then checked with `PRAGMA integrity_check` before the manifest is written.

`.backup` remains a valid manual alternative; `VACUUM INTO` is what the command
uses (SQLite 3.27+).

## What a bundle contains

```text
<BACKUP_DIR>/
    manifest.json       # format/versions, SHA-256 + size for every file
    autofix.db          # consistent VACUUM INTO snapshot
    artifacts/<sha256>  # one content-addressed copy per artifact row
```

`manifest.json` has this shape (values shown are illustrative):

```json
{
  "format": "autofix-backup",
  "format_version": 1,
  "created_at": "2026-10-19T15:00:00+00:00",
  "tool_version": "0.1.0",
  "schema_version": 0,
  "database": {
    "file": "autofix.db",
    "sha256": "<64 hex characters>",
    "size_bytes": 196608
  },
  "artifacts": [
    {
      "source_path": "C:\\...\\autofix.db/../artifacts/scan.json",
      "bundle_path": "artifacts/<sha256>",
      "sha256": "<64 hex characters>",
      "size_bytes": 1234,
      "declared_checksum": "<sha256 recorded in the artifacts table>"
    }
  ],
  "artifact_count": 1,
  "source": { "data_dir": "C:\\...", "db_path": "C:\\...\\autofix.db" },
  "warnings": []
}
```

Notes on the fields:

- `schema_version` is SQLite's `PRAGMA user_version`. CodeMend uses an
  additive self-healing schema and does not stamp a version, so it is `0` for a
  database created by this release.
- `declared_checksum` is what the `artifacts` table recorded. The bundle's
  `sha256` is recomputed from the file. If they differ at backup time the file
  is still captured and a warning is added to the manifest; `db check` reports
  the same mismatch.
- Artifact rows whose file is missing are **not** copied; a warning names them.
  Restore then has nothing to verify for that row, and `db check` will report
  the artifact as missing.
- A file with the same content is stored once (`bundle_path` is
  `artifacts/<sha256>`), even if several artifact rows point at it.
- The manifest is written **last**. A bundle without `manifest.json` is not a
  bundle and restore refuses it.

## What restore guarantees

Restore is deliberately conservative, in this order:

1. **Manifest** is read and validated (format, version, required fields).
2. **Every file is verified** against the manifest's size and SHA-256. All
   problems are collected into one error. This includes the database file and
   every artifact.
3. **The bundle database** must pass `PRAGMA integrity_check` and
   `PRAGMA foreign_key_check`.
4. **Overwrite gate.** If the live database has at least one row in any user
   table, or the live artifact directory contains any file, `--force` is
   required. A database that exists but holds zero rows (for example straight
   after `codemend init`) may be replaced without `--force`.
5. **Staging.** The database and artifacts are copied into a temporary
   `.autofix-restore-*` directory beside the live database. The staged database
   is switched to WAL, artifact rows have their absolute `path` rewritten to
   the restored `<data_dir>/artifacts/<sha256>` location, and integrity +
   foreign-key checks run again.
6. **Swap.** WAL/SHM sidecars and the old database/artifacts are moved into a
   rollback directory; the staged files are moved into place. If the swap
   fails, the old files are moved back. If the rollback itself fails, the error
   names the rollback directory where the previous state is preserved, and the
   command exits `1`.

Consequences:

- A corrupt or truncated bundle is rejected **before** live state is touched.
  Tests assert the live database bytes and artifact bytes are unchanged after a
  rejected restore.
- Because artifact paths are rewritten, restoring into a **different** absolute
  data directory works. That is a change from the old manual procedure, which
  left every row pointing at the old path.
- Artifact files are content-addressed on restore, so the original filename is
  not preserved; the database path is rewritten to the new location.

## Manual fallback

If you install an older release that lacks these commands, or you are recovering
a bundle by hand, the old cold-copy procedure still applies:

1. Close every `autofix` process.
2. Copy `autofix.db`, `autofix.db-wal` (if present), `autofix.db-shm` (if
   present), and `artifacts/` in one batch.
3. Restore into the identical absolute data directory if you copy files
   directly; the built-in restore is the only supported path that rewrites
   artifact locations.

Do **not** copy `autofix.db` alone while a `-wal` file exists.

## Verify a restore

The built-in check is the primary gate:

```bash
codemend db check             # human table; exit 4 if anything fails
codemend --json db check      # machine document
```

It runs:

- `PRAGMA integrity_check` on the live database;
- `PRAGMA foreign_key_check`;
- `PRAGMA journal_mode` (must be `wal`);
- a SHA-256 and size check for every `artifacts` table row whose file exists,
  plus a missing-file list.

Then confirm the data is readable and expected runs are present:

```bash
codemend runs --limit 10
codemend status <A_KNOWN_RUN_ID>
codemend findings <A_KNOWN_RUN_ID> --evidence
```

`findings --evidence` prints `checksum=... verified=yes|no` per evidence row.
**`verified=no` means the restore is incomplete or wrong.** The old caveat still
applies to the `findings`/`report` commands: they do not change their exit code
for unverified evidence. `codemend db check` does, and is the check to gate on.

Manual equivalents, if you need them:

```bash
sqlite3 "<data_dir>/autofix.db" "PRAGMA integrity_check;"
sqlite3 "<data_dir>/autofix.db" "PRAGMA foreign_key_check;"
```

## Upgrade, downgrade and rollback

An upgrade does not need a migration step: the first command after installing a
newer version runs an additive, idempotent schema pass. The full behaviour,
including the unused Alembic path and the rollback rules, is in
[`operations.md`](operations.md#upgrade-schema-migration-and-rollback).

For backups specifically:

- **Back up before every upgrade** - the pre-upgrade database is your only
  rollback target.
- **Rolling back** means installing the older binary *and* restoring the
  matching database. Do not point an older binary at a newer database; the
  schema pass only adds columns, it never reverses changes.
- A restore accepts a bundle written by a **different tool version** only when
  the bundle format is still version 1 and the manifest's `schema_version`
  matches the snapshot database's `PRAGMA user_version`. A different
  `tool_version` is reported as a warning (JSON `warnings`, and on stderr in
  human output) and the restore proceeds, because the schema pass is additive.
  Any other `format_version` (for example `0` or `2`) and a manifest/snapshot
  `schema_version` disagreement are rejected before live state is touched.
  This is a bundle-format guarantee, not a promise that a future release's
  *schema* is compatible: do not restore a bundle written by a newer release
  into an older binary.

## Retention

Defaults come from `StorageConfig` and are configurable in `config.toml`:

```toml
[storage]
artifact_retention_days = 30
audit_retention_days = 90
```

`codemend clean` removes AutoFix-owned temporary worktrees and expired
artifacts; it defaults to **dry-run**, so run it without `--no-dry-run` first:

```bash
codemend clean              # report only
codemend clean --no-dry-run # actually delete
```

What `clean` actually does (`application/lifecycle_service.py`):

- removes directories under `<data_dir>/worktrees/` whose name starts with
  `repair-` or contains `autofix`;
- deletes every artifact row whose `retention_deadline` has passed, and the
  file it points at;
- reports `dry_run`, `worktrees_removed`, `artifacts_removed` and `bytes_freed`
  (the same fields the JSON output uses).

**Known gap.** Spec section 8.3 requires that `clean` must not delete artifacts
referenced by active runs or retained audit records. That reference check is
**not implemented**: an artifact whose retention deadline has passed is deleted
regardless of whether a finding, evidence row or audit record still points at
it. There is also no per-artifact-category retention (spec 8.4); only the two
global settings above exist. Until that is fixed, treat `clean --no-dry-run` as
destructive, and back up first if the artifacts matter.

## Worktrees are not backed up

`<data_dir>/worktrees/` holds disposable Git worktrees created per repair
attempt. They are removed after each attempt, on success and on failure. If a
crash leaves one behind, `codemend clean` handles it. Backing them up is
pointless and can confuse state recovery.

## What is not protected

- The database and artifacts are **not encrypted**. Anyone who can read your
  data directory or bundle can read scan findings, source excerpts and patch
  diffs.
- The manifest is an unkeyed integrity checksum, not a signature. It detects
  accidental corruption and partial copies; an attacker who can rewrite both a
  file and `manifest.json` is not detected.
- The config file is not part of a bundle.
- There is no scheduled/automatic backup. Run `codemend backup create` yourself
  or wrap it in your own scheduler.
- Backup under **concurrent writers** is covered by a short smoke test: a writer
  thread commits rows while `VACUUM INTO` runs, and the snapshot is verified to
  be internally consistent and to contain the writes committed before the read
  transaction. It is not a soak test or a high-contention benchmark.
- Restore checks bundle-internal consistency (`format_version`, and the
  manifest's `schema_version` against the snapshot's `PRAGMA user_version`) but
  cannot know whether a future release's schema is compatible. Do not restore a
  bundle written by a newer release into an older binary; `manifest.json`
  records both versions so you can compare before restoring.
- `db check` verifies files referenced by the `artifacts` table. Unreferenced
  files in the artifact directory are not reported.
- Linux/macOS behaviour of these commands is platform-neutral Python, but this
  release was exercised on Windows only (the test suite also contains a POSIX
  process-group test that skips on Windows; see `operations.md`).

## What was actually exercised

Tests in `tests/unit/test_backup_restore.py` (run on Windows, Python 3.11.9,
temporary directories only, no network):

- a bundle contains a valid snapshot, a manifest whose database SHA-256/size
  match the snapshot, and a content-addressed artifact copy whose SHA-256
  matches its manifest entry;
- `backup create` refuses a non-empty destination and does not delete its
  contents;
- restore round-trips a run and its artifact, rewrites the artifact path into
  the restored artifact directory, and restores into a fresh directory without
  `--force`;
- restore without `--force` is refused when live state exists, and the refusal
  leaves the rows and artifact bytes unchanged;
- a tampered artifact and a tampered database are both rejected with a checksum
  error, while the live database and artifact bytes stay byte-for-byte
  unchanged and no staging directory is left behind;
- `db check` reports a healthy database, detects an artifact checksum mismatch,
  detects a missing artifact, flags a non-WAL database, and reports a missing
  database as failed;
- the CLI creates a bundle, runs `db check --json`, restores with `--force`, and
  returns exit `4` from `db check --json` after the live artifact is corrupted;
- a failure injected at the final swap step (installing staged artifacts, after
  the staged database was already installed) rolls the previous database and
  artifacts back and removes the staging directory;
- a writer thread commits audit events while `VACUUM INTO` runs; the snapshot
  passes `integrity_check` and contains the seed row plus the writes committed
  before the snapshot began, never more than were committed;
- a manifest with `format_version` `0` or `2` is rejected, a manifest whose
  `schema_version` disagrees with the snapshot database is rejected, and a
  different `tool_version` is accepted with a warning.

These tests run in temporary directories with no network. The concurrent-writer
case is a short smoke test, not a soak test. The POSIX process-group path is
covered by the broker test on a POSIX host or, on this Windows machine, through
WSL Ubuntu's `python3`; see
[`operations.md`](operations.md#scanner-process-tree-termination).