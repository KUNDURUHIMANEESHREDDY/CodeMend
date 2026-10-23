# AutoFix OS Web Control Center

This directory contains the browser control center and Repair IDE for the existing AutoFix OS API.\n\nOpen `control-center.html` for the expanded workspace experience (repository explorer, source editor, findings, repair graph, activity timeline, security challenge catalog, verification evidence, audit trail, and fixed read-only Git inspection). `index.html` remains the original dashboard shell.

## Start the UI

Serve this directory over HTTP rather than opening the HTML as a `file://` URL:

```bash
python -m http.server 4173 --directory web
```

Then open `http://127.0.0.1:4173`. In **Connection settings**, set the API base URL, enter the configured `AUTOFIX_API_KEY`, and select a repository. The API key is held in page memory only and is cleared when you disconnect or reload the page.

The API must be started separately using the project's existing FastAPI entry point. Configure CORS for the exact UI origin before connecting from a different port. Do not expose an unauthenticated development API on a public interface.

## Expanded workspace APIs

The expanded control center uses these authenticated routes mounted by `src/autofix_os/main.py`:

- `GET /workspace/{repository_id}/tree` — bounded repository file listing; excludes Git internals, dependency/cache directories, common secret files, symlinks, and oversized files.
- `GET /workspace/{repository_id}/file?path=...` — read a UTF-8 file by repository-relative path.
- `PUT /workspace/{repository_id}/file?path=...` — save a file with an optimistic concurrency check; requires admin role and writes an audit event.
- `GET /workspace/{repository_id}/terminal/status`, `diff-stat`, `diff`, `head` — fixed read-only Git inspection commands; arbitrary shell commands are not accepted.
- `GET /workspace/security/challenge-catalog` — approved challenge catalog only. It does **not** inject vulnerabilities or claim a resilience test ran.

Workspace file operations currently require a registered local Git checkout. GitHub-hosted repository clone/fetch and secure disposable-worktree challenge execution are not yet implemented. Challenge execution remains disabled by design until an isolated runner, cleanup guarantees, and independent verification gates are available.

## Current integration

The UI uses existing endpoints in `src/autofix_os/api/routes.py`:

- `GET /health/ready`
- `GET /repositories`
- `GET /repositories/{repository_id}/findings`
- `GET /repositories/{repository_id}/audit-events`
- `POST /repositories/{repository_id}/scans`
- `POST /findings/{finding_id}/repair-tasks`
- `GET /repair-attempts/{attempt_id}/verification`

The UI can connect, load repositories, refresh findings and audit events, start a scan, and create a repair task for a selected finding. It deliberately does not claim a repair is complete just because a task was queued.

## Explicitly incomplete parts

This is an initial frontend integration, not a claim that every IDE capability is complete or production-certified:

- The editor's sample files are preview fixtures. The current API does not expose a repository file-tree/content endpoint, so the editor cannot yet browse or edit real repository files.
- The integrated terminal provides safe, read-only UI shortcuts. It does not execute arbitrary shell commands in the browser.
- The UI can create repair tasks, but a full task worker lifecycle, live streaming events, and end-to-end browser execution must be wired and tested before calling the IDE fully operational.
- Patch review/acceptance and GitHub PR creation should use the existing backend's independent verification and approval gates; they must not be implemented as direct browser writes.
- The graph currently visualizes the repair lifecycle; live per-task graph state requires a persisted task/event feed.

These limits are intentional: the browser is not a trusted execution environment, and the UI must not bypass the CLI/API's sandbox, authorization, verification, or approval rules.

## Security notes

- Keep `AUTOFIX_API_KEY` secret. Do not put it in this repository or a frontend environment file.
- Use HTTPS outside local development.
- Restrict API CORS to trusted origins and keep default-deny API authentication enabled.
- Never run repository-provided commands directly in the browser process.
- Do not accept or publish a patch until the backend has independently verified its integrity, base commit, regression checks, and security rescan.
