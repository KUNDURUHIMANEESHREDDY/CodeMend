# AutoFix OS Web Control Center

This directory contains the first browser-based control center and Repair IDE shell for the existing AutoFix OS API.

## Start the UI

Serve this directory over HTTP rather than opening the HTML as a `file://` URL:

```bash
python -m http.server 4173 --directory web
```

Then open `http://127.0.0.1:4173`. In **Connection settings**, set the API base URL, enter the configured `AUTOFIX_API_KEY`, and select a repository. The API key is held in page memory only and is cleared when you disconnect or reload the page.

The API must be started separately using the project's existing FastAPI entry point. Configure CORS for the exact UI origin before connecting from a different port. Do not expose an unauthenticated development API on a public interface.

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
