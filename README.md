# AutoFix OS (Phase 1, 2 & 3 — Repository Foundation, Execution Plane, Auth & Dashboard)

Autonomous codebase analysis and repair platform. This repository implements:
- **Phase 1: Repository Foundation**
- **Phase 2: Container Sandbox Broker + Additional Scanners**
- **Phase 3: Resource-Level Authorization & Web Dashboard**
per the project specification in `autofix_os_production_spec.md`.

## Prerequisites

- Python 3.11+
- Git
- (Optional) Docker Desktop for PostgreSQL/Redis and Container Sandbox execution

## Install

```powershell
python -m pip install -e ".[dev]"
```

## Run (SQLite default)

```powershell
$env:PYTHONPATH = "src"
uvicorn autofix_os.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/dashboard (or http://127.0.0.1:8000/) for the interactive web dashboard, and http://127.0.0.1:8000/docs for API documentation.

## Database migrations

```powershell
$env:PYTHONPATH = "src"
alembic upgrade head
```

To use PostgreSQL, set `AUTOFIX_DATABASE_URL=postgresql+psycopg2://autofix:autofix@localhost:5432/autofix`
and start services with `docker compose up -d`.

## Test

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q
python -m ruff check src tests
```

## Scope & Capabilities

- **Repository Foundation (Phase 1):** Typed data models (`Repository`, `AnalysisRun`, `Finding`, `RepairAttempt`, `Patch`, `VerificationCheck`, `AuditEvent`), migrations, FastAPI control plane, safe local Git worktree lifecycle.
- **Container Sandbox Broker (Phase 2):** Disposable Docker container execution (`ContainerSandboxBroker`, `ContainerPolicy`) with CPU, memory, PIDs, and file descriptor limits, network isolation (`none`), non-root execution (`1000:1000`), read-only rootfs, tmpfs scratch spaces, scrubbed environment variables, forbidden mount rejection, and secret redaction.
- **Scanner Suite (Phase 2):** Pluggable adapters for Ruff, Secrets regex, Bandit, Semgrep, Mypy, Pyright, OSV-Scanner, Gitleaks, Checkov, and Trivy, wired into a centralized scanner registry with finding deduplication and normalization.
- **Resource-Level Authorization (Phase 3):**
  - Role-based access control with four permission tiers: `viewer` (read-only), `developer` (scans & repairs), `maintainer` (patch acceptance), and `admin` (repository management).
  - Multi-tenant organization isolation (`organization_id`) and repository access allowlists (`allowed_repositories`).
  - Production `AUTOFIX_API_KEY` enforcement preventing unauthorized access.
  - Granular audit trail tracking repository registration, scan executions, repair tasks, and patch approvals.
- **Web Dashboard (Phase 3):** Usable, self-contained interactive web interface at `/dashboard` supporting repository registration, scan execution, scanner outcome visibility, finding exploration with full traceability (finding -> evidence -> commit SHA), repair task triggering, diff review, and audit trail inspection.