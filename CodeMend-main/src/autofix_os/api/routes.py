"""FastAPI route definitions."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import uuid
from datetime import UTC
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from autofix_os.audit.audit import record_event
from autofix_os.auth.auth import (
    can_access_repository,
    check_repository_access,
    require_role,
)
from autofix_os.auth.token import make_token
from autofix_os.config.loader import load_config
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db import get_session
from autofix_os.db.models import (
    AnalysisRun,
    AuditEvent,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
    Repository,
    ScannerExecution,
    User,
    VerificationCheck,
    WebhookDelivery,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.discovery import discover, discover_test_commands
from autofix_os.findings.normalizer import normalize_findings
from autofix_os.github.github import verify_webhook_signature
from autofix_os.orchestration.repair_executor import execute_repair
from autofix_os.policy.policy import policy_digest
from autofix_os.repository import (
    get_head_sha,
    get_status,
    is_git_repo,
)
from autofix_os.scanners.registry import default_scanners
from autofix_os.security.path_safety import validate_repo_path

router = APIRouter()

def _parse_json(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return v



class RegisterLocalRepoRequest(BaseModel):
    path: str
    display_name: str | None = None
    allowed_roots: list[str] | None = None
    organization_id: str | None = None


class RepositoryResponse(BaseModel):
    id: str
    provider: str
    display_name: str
    canonical_location: str
    default_branch: str | None = None
    status: str | None = None
    organization_id: str | None = None


@router.post("/repositories/local", response_model=RepositoryResponse)
def register_local_repo(
    req: RegisterLocalRepoRequest,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("admin")),
) -> RepositoryResponse:
    roots = [Path(r) for r in (req.allowed_roots or [])]
    try:
        resolved = validate_repo_path(req.path, roots)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not is_git_repo(resolved):
        raise HTTPException(status_code=400, detail="path is not a git repository")
    status = get_status(resolved)
    repo = Repository(
        provider="local",
        display_name=req.display_name or str(resolved),
        canonical_location=str(resolved),
        default_branch=status.branch,
        status="registered",
        organization_id=req.organization_id or user.get("organization_id"),
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)

    record_event(
        db,
        repo.id,
        "repository_registered",
        actor=user.get("subject"),
        details={"provider": repo.provider, "path": str(resolved), "display_name": repo.display_name},
    )
    db.commit()

    return RepositoryResponse(
        id=repo.id,
        provider=repo.provider,
        display_name=repo.display_name,
        canonical_location=repo.canonical_location,
        default_branch=repo.default_branch,
        status=repo.status,
        organization_id=repo.organization_id,
    )


@router.get("/repositories", response_model=list[RepositoryResponse])
def list_repositories(
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[RepositoryResponse]:
    all_repos = db.query(Repository).all()
    repos = [r for r in all_repos if can_access_repository(r, user)]
    return [
        RepositoryResponse(
            id=r.id,
            provider=r.provider,
            display_name=r.display_name,
            canonical_location=r.canonical_location,
            default_branch=r.default_branch,
            status=r.status,
            organization_id=r.organization_id,
        )
        for r in repos
    ]


@router.get("/repositories/{repository_id}", response_model=RepositoryResponse)
def get_repository(
    repository_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> RepositoryResponse:
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)
    return RepositoryResponse(
        id=repo.id,
        provider=repo.provider,
        display_name=repo.display_name,
        canonical_location=repo.canonical_location,
        default_branch=repo.default_branch,
        status=repo.status,
        organization_id=repo.organization_id,
    )


@router.get("/repositories/{repository_id}/discovery")
def repository_discovery(
    repository_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)

    path = Path(repo.canonical_location)
    result = discover(path)
    return {
        "languages": result.languages,
        "manifests": result.manifests,
        "test_dirs": result.test_dirs,
        "unsupported": result.unsupported,
        "test_commands": discover_test_commands(path),
    }


class ScanRequest(BaseModel):
    base_commit_sha: str | None = None
    idempotency_key: str | None = None


class ScanResponse(BaseModel):
    id: str
    repository_id: str
    base_commit_sha: str
    status: str
    #: SHA-256 of the effective policy the run was created under (spec 14.1).
    policy_digest: str | None = None


#: The API has no per-run config object: a scan runs with the deployment's
#: effective configuration, so the digest is taken over that. A broken global
#: config file must not break scanning, so it falls back to the defaults the
#: scanner loop below would have used anyway.
def _effective_policy_digest() -> str:
    try:
        config, _ = load_config()
    except Exception:  # noqa: BLE001 - an invalid config must not block a scan
        config = AutoFixConfig()
    return policy_digest(config)


@router.post("/repositories/{repository_id}/scans", response_model=ScanResponse)
def start_scan(
    repository_id: str,
    req: ScanRequest | None = None,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("developer")),
) -> ScanResponse:
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)

    path = Path(repo.canonical_location)
    sha = (req.base_commit_sha if req else None) or get_head_sha(path)
    if sha is None:
        raise HTTPException(status_code=400, detail="cannot determine commit sha")

    # idempotency check
    if req and req.idempotency_key:
        from autofix_os.db.models import IdempotencyKey

        existing = db.query(IdempotencyKey).filter(IdempotencyKey.scope == "scan", IdempotencyKey.key == req.idempotency_key).first()
        if existing and existing.result_ref:
            run = db.query(AnalysisRun).filter(AnalysisRun.id == existing.result_ref).first()
            if run:
                return ScanResponse(id=run.id, repository_id=repo.id, base_commit_sha=run.base_commit_sha, status=run.status, policy_digest=run.policy_digest)

    run = AnalysisRun(repository_id=repo.id, base_commit_sha=sha, status="running", run_type="scan", policy_digest=_effective_policy_digest())
    db.add(run)
    db.commit()
    db.refresh(run)

    record_event(
        db,
        repo.id,
        "scan_started",
        analysis_run_id=run.id,
        actor=user.get("subject"),
        details={"base_commit_sha": sha},
    )
    db.commit()

    if req and req.idempotency_key:
        from autofix_os.db.models import IdempotencyKey

        ik = IdempotencyKey(scope="scan", key=req.idempotency_key, result_ref=run.id)
        db.add(ik)
        db.commit()

    # Run real scanners
    adapters = default_scanners()
    for adapter in adapters:
        se = ScannerExecution(analysis_run_id=run.id, scanner_name=adapter.name, scanner_version=getattr(adapter, "version", None), status="running")
        db.add(se)
        db.commit()
        db.refresh(se)

        if not adapter.is_available():
            se.status = "not_installed"
            se.finished_at = None
            db.commit()
            continue
        result = adapter.run(str(path))
        se.status = result.status
        se.exit_code = 0 if result.status == "completed" else 1
        from datetime import datetime

        se.finished_at = datetime.now(UTC)
        se.scanner_version = result.scanner_version
        se.error_code = result.error
        db.commit()

        if result.status == "completed":
            findings = normalize_findings(repo.id, run.id, sha, result.scanner_name, result.scanner_version, result.findings)
            # dedup by fingerprint: skip if already exists for repo
            existing_fps = {f.fingerprint for f in db.query(FindingORM).filter(FindingORM.repository_id == repo.id).all()}
            for f in findings:
                if f.fingerprint in existing_fps:
                    # update last_seen
                    ef = db.query(FindingORM).filter(FindingORM.fingerprint == f.fingerprint).first()
                    if ef:
                        ef.last_seen_at = f.last_seen_at or ef.last_seen_at
                    continue
                orm = FindingORM(
                    repository_id=f.repository_id,
                    analysis_run_id=f.analysis_run_id,
                    fingerprint=f.fingerprint,
                    category=f.category,
                    rule_id=f.rule_id,
                    title=f.title,
                    description=f.description,
                    severity=f.severity,
                    confidence=f.confidence,
                    status=f.status,
                    file_path=f.file_path,
                    start_line=f.start_line,
                    end_line=f.end_line,
                    source_scanner=f.source_scanner,
                    source_evidence=json.dumps(f.source_evidence) if f.source_evidence is not None else None,
                    scanner_version=f.scanner_version,
                    commit_sha=f.commit_sha,
                )
                db.add(orm)
                existing_fps.add(f.fingerprint)
            db.commit()

    run.status = "completed"
    db.commit()
    db.refresh(run)

    record_event(
        db,
        repo.id,
        "scan_completed",
        analysis_run_id=run.id,
        actor=user.get("subject"),
        details={"status": run.status, "base_commit_sha": sha},
    )
    db.commit()

    return ScanResponse(id=run.id, repository_id=repo.id, base_commit_sha=run.base_commit_sha, status=run.status, policy_digest=run.policy_digest)


@router.get("/scans/{scan_id}", response_model=ScanResponse)
def get_scan(
    scan_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> ScanResponse:
    run = db.query(AnalysisRun).filter(AnalysisRun.id == scan_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="scan not found")
    if run.repository:
        check_repository_access(run.repository, user)
    return ScanResponse(id=run.id, repository_id=run.repository_id, base_commit_sha=run.base_commit_sha, status=run.status, policy_digest=run.policy_digest)


@router.get("/scans/{scan_id}/scanner-executions")
def list_scanner_executions(
    scan_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    run = db.query(AnalysisRun).filter(AnalysisRun.id == scan_id).first()
    if run and run.repository:
        check_repository_access(run.repository, user)
    ses = db.query(ScannerExecution).filter(ScannerExecution.analysis_run_id == scan_id).all()
    return [{"id": s.id, "scanner": s.scanner_name, "version": s.scanner_version, "status": s.status, "exit_code": s.exit_code, "duration": None, "error": s.error_code} for s in ses]


@router.get("/repositories/{repository_id}/findings")
def list_findings(
    repository_id: str,
    severity: str | None = None,
    status: str | None = None,
    category: str | None = None,
    rule_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)

    q = db.query(FindingORM).filter(FindingORM.repository_id == repository_id)
    if severity:
        q = q.filter(FindingORM.severity == severity)
    if status:
        q = q.filter(FindingORM.status == status)
    if category:
        q = q.filter(FindingORM.category == category)
    if rule_id:
        q = q.filter(FindingORM.rule_id == rule_id)
    findings = q.offset(offset).limit(limit).all()
    return [
        {
            "id": f.id,
            "fingerprint": f.fingerprint,
            "category": f.category,
            "rule_id": f.rule_id,
            "title": f.title,
            "description": f.description,
            "severity": f.severity,
            "confidence": f.confidence,
            "status": f.status,
            "file_path": f.file_path,
            "start_line": f.start_line,
            "end_line": f.end_line,
            "source_scanner": f.source_scanner,
            "commit_sha": f.commit_sha,
        }
        for f in findings
    ]


@router.get("/findings/{finding_id}")
def get_finding(
    finding_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    f = db.query(FindingORM).filter(FindingORM.id == finding_id).first()
    if f is None:
        raise HTTPException(status_code=404, detail="finding not found")
    if f.repository:
        check_repository_access(f.repository, user)
    return {"id": f.id, "fingerprint": f.fingerprint, "category": f.category, "rule_id": f.rule_id, "title": f.title, "description": f.description, "severity": f.severity, "confidence": f.confidence, "status": f.status, "file_path": f.file_path, "start_line": f.start_line, "end_line": f.end_line, "source_scanner": f.source_scanner, "source_evidence": _parse_json(f.source_evidence), "scanner_version": f.scanner_version, "commit_sha": f.commit_sha}


class ExecuteRepairRequest(BaseModel):
    patch_diff: str | None = None


class RepairTaskRequest(BaseModel):
    finding_id: str | None = None
    idempotency_key: str | None = None


@router.post("/findings/{finding_id}/repair-tasks", status_code=202)
def create_repair_task(
    finding_id: str,
    req: RepairTaskRequest | None = None,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("developer")),
) -> dict[str, Any]:
    finding = db.query(FindingORM).filter(FindingORM.id == finding_id).first()
    if finding is None:
        raise HTTPException(status_code=404, detail="finding not found")
    repo = db.query(Repository).filter(Repository.id == finding.repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)

    idem = req.idempotency_key if req else None
    if idem:
        existing = db.query(RepairTask).filter(RepairTask.idempotency_key == idem).first()
        if existing:
            return {"id": existing.id, "finding_id": existing.finding_id, "status": existing.status}

    task = RepairTask(
        finding_id=finding.id,
        analysis_run_id=finding.analysis_run_id,
        base_commit_sha=finding.commit_sha or get_head_sha(Path(repo.canonical_location)) or "",
        status="queued",
        current_stage="queued",
        attempt_cap=3,
        idempotency_key=idem,
    )
    db.add(task)
    finding.status = "in-repair"
    db.commit()
    db.refresh(task)

    record_event(
        db,
        repo.id,
        "repair_task_created",
        analysis_run_id=finding.analysis_run_id,
        actor=user.get("subject"),
        details={"task_id": task.id, "finding_id": finding.id},
    )
    db.commit()

    return {"id": task.id, "finding_id": task.finding_id, "status": task.status}


@router.get("/repair-tasks/{task_id}")
def get_repair_task(
    task_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    task = db.query(RepairTask).filter(RepairTask.id == task_id).first()
    if task is None:
        raise HTTPException(status_code=404, detail="repair task not found")
    return {"id": task.id, "finding_id": task.finding_id, "status": task.status, "current_stage": task.current_stage, "base_commit_sha": task.base_commit_sha, "outcome_reason": task.outcome_reason, "attempt_cap": task.attempt_cap}


@router.post("/repair-tasks/{task_id}/execute")
def execute_repair_task(
    task_id: str,
    req: ExecuteRepairRequest | None = None,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("developer")),
) -> dict[str, Any]:
    task = db.query(RepairTask).filter(RepairTask.id == task_id).first()
    if task is None:
        raise HTTPException(status_code=404, detail="repair task not found")

    patch_diff = req.patch_diff if req else None
    try:
        result = execute_repair(db, task_id, patch_diff)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    finding = db.query(FindingORM).filter(FindingORM.id == task.finding_id).first()
    if finding:
        record_event(
            db,
            finding.repository_id,
            "repair_task_executed",
            analysis_run_id=task.analysis_run_id,
            actor=user.get("subject"),
            details={"task_id": task.id, "status": result.get("status") if isinstance(result, dict) else str(result)},
        )
        db.commit()

    return result


@router.get("/repair-tasks/{task_id}/attempts")
def list_attempts(
    task_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    attempts = db.query(RepairAttempt).filter(RepairAttempt.repair_task_id == task_id).all()
    return [{"id": a.id, "attempt_number": a.attempt_number, "status": a.status, "started_at": str(a.started_at), "finished_at": str(a.finished_at) if a.finished_at else None, "result_summary": a.result_summary} for a in attempts]


@router.get("/repair-attempts/{attempt_id}/diff")
def get_diff(
    attempt_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> dict[str, Any]:
    pa = db.query(PatchArtifact).filter(PatchArtifact.repair_attempt_id == attempt_id).first()
    diff_text = ""
    if pa and pa.diff_ref:
        try:
            diff_text = Path(pa.diff_ref).read_text(encoding="utf-8", errors="replace")
        except Exception:
            diff_text = ""
    return {"attempt_id": attempt_id, "diff": diff_text, "changed_files": json.loads(pa.changed_files) if (pa and pa.changed_files) else [], "content_hash": pa.content_hash if pa else None}


@router.get("/repair-attempts/{attempt_id}/verification")
def get_verification(
    attempt_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    checks = db.query(VerificationCheck).filter(VerificationCheck.repair_attempt_id == attempt_id).all()
    return [{"id": c.id, "check_type": c.check_type, "command": c.command_or_rule, "status": c.status, "exit_code": c.exit_code, "duration": c.duration_seconds, "required": True} for c in checks]


@router.post("/repair-attempts/{attempt_id}/discard")
def discard_attempt(
    attempt_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("developer")),
) -> dict[str, Any]:
    attempt = db.query(RepairAttempt).filter(RepairAttempt.id == attempt_id).first()
    if attempt is None:
        raise HTTPException(status_code=404, detail="attempt not found")
    attempt.status = "cancelled"
    db.commit()

    if attempt.finding:
        record_event(
            db,
            attempt.finding.repository_id,
            "attempt_discarded",
            repair_attempt_id=attempt.id,
            actor=user.get("subject"),
        )
        db.commit()

    return {"status": "discarded"}


@router.post("/repair-attempts/{attempt_id}/accept")
def accept_attempt(
    attempt_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("maintainer")),
) -> dict[str, Any]:
    attempt = db.query(RepairAttempt).filter(RepairAttempt.id == attempt_id).first()
    if attempt is None:
        raise HTTPException(status_code=404, detail="attempt not found")
    attempt.status = "accepted"
    db.commit()

    if attempt.finding:
        record_event(
            db,
            attempt.finding.repository_id,
            "attempt_accepted",
            repair_attempt_id=attempt.id,
            actor=user.get("subject"),
        )
        db.commit()

    return {"status": "accepted", "attempt_id": attempt.id}


@router.get("/repositories/{repository_id}/audit-events")
def list_repository_audit_events(
    repository_id: str,
    db: Session = Depends(get_session),
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    repo = db.query(Repository).filter(Repository.id == repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    check_repository_access(repo, user)

    events = (
        db.query(AuditEvent)
        .filter(AuditEvent.repository_id == repository_id)
        .order_by(AuditEvent.timestamp.desc())
        .all()
    )
    return [
        {
            "id": e.id,
            "event_type": e.event_type,
            "timestamp": str(e.timestamp),
            "actor": e.actor,
            "details": _parse_json(e.details),
            "analysis_run_id": e.analysis_run_id,
            "repair_attempt_id": e.repair_attempt_id,
        }
        for e in events
    ]


@router.post("/github/webhook")
async def github_webhook(request: Request, db: Session = Depends(get_session)) -> dict[str, Any]:
    secret = os.getenv("AUTOFIX_GITHUB_WEBHOOK_SECRET", "")
    body = await request.body()
    sig = request.headers.get("X-Hub-Signature-256", "")
    if secret and not verify_webhook_signature(secret, body, sig):
        raise HTTPException(status_code=401, detail="invalid signature")
    delivery_id = request.headers.get("X-GitHub-Delivery", "")
    event_type = request.headers.get("X-GitHub-Event", "")
    # idempotency
    if delivery_id:
        existing = db.query(WebhookDelivery).filter(WebhookDelivery.delivery_id == delivery_id).first()
        if existing:
            return {"status": "duplicate", "delivery_id": delivery_id}
    wd = WebhookDelivery(provider="github", delivery_id=delivery_id or str(uuid.uuid4()), event_type=event_type, signature_status="verified" if secret else "unverified", processing_result="received")
    db.add(wd)
    db.commit()
    return {"status": "accepted", "delivery_id": wd.delivery_id}


@router.get("/health/live")
def live() -> dict[str, Any]:
    return {"status": "ok"}


@router.get("/health/ready")
def ready(db: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="not ready") from exc


# ---------------------------------------------------------------------------
# Settings (legacy web control plane)
#
# No Settings ORM model exists in db/models.py, so settings are backed by a
# simple in-memory dict store (see task contract: "create a simple
# in-memory/dict-backed store if none exists"). Return shapes match the
# frontend Setting interface in web/lib/api.ts.
# ---------------------------------------------------------------------------

_SETTING_CATEGORIES = ("general", "severity", "language", "notification")

_SEED_SETTINGS = [
    {
        "id": "org-members",
        "label": "Organization members",
        "description": "Manage org members and billing.",
        "category": "general",
        "enabled": True,
    },
    {
        "id": "slack-integration",
        "label": "Slack integration",
        "description": "Connect Slack to receive review and CI notifications.",
        "category": "severity",
        "enabled": False,
    },
    {
        "id": "custom-labelers",
        "label": "Custom labelers",
        "description": "Configure PR label rules (name, color, auto-apply).",
        "category": "language",
        "enabled": True,
    },
    {
        "id": "mcp-servers",
        "label": "MCP servers",
        "description": "Connect Model Context Protocol servers to extend CodeMend.",
        "category": "notification",
        "enabled": False,
    },
]

#: In-memory store keyed by setting id. Resets on server restart (acceptable
#: for the legacy web layer pending a real Settings model + migration).
_SETTINGS: dict[str, dict[str, Any]] = {str(s["id"]): dict(s) for s in _SEED_SETTINGS}


class SettingResponse(BaseModel):
    id: str
    label: str
    description: str
    category: str
    enabled: bool


class ToggleSettingRequest(BaseModel):
    enabled: bool


@router.get("/settings", response_model=list[SettingResponse])
def list_settings(
    category: str | None = None,
    user: dict[str, Any] = Depends(require_role("viewer")),
) -> list[SettingResponse]:
    """List settings, optionally filtered by category."""
    items = list(_SETTINGS.values())
    if category:
        items = [s for s in items if s["category"] == category]
    return [SettingResponse(**s) for s in items]


@router.patch("/settings/{setting_id}", response_model=SettingResponse)
def update_setting(
    setting_id: str,
    req: ToggleSettingRequest,
    user: dict[str, Any] = Depends(require_role("developer")),
) -> SettingResponse:
    """Update/toggle a single setting's enabled flag."""
    if setting_id not in _SETTINGS:
        raise HTTPException(status_code=404, detail="setting not found")
    _SETTINGS[setting_id]["enabled"] = bool(req.enabled)
    return SettingResponse(**_SETTINGS[setting_id])


# ---------------------------------------------------------------------------
# Auth (login / signup)
# ---------------------------------------------------------------------------

_PASSWORD_SALT_BYTES = 16


def _hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 (stdlib only; no new dep).

    Returns ``salt$hash`` so verification can re-derive with the same salt.
    """
    salt = secrets.token_bytes(_PASSWORD_SALT_BYTES)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 210_000)
    return f"{_b64url(salt)}${_b64url(dk)}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_b64, hash_b64 = stored.split("$", 1)
    except ValueError:
        return False
    try:
        salt = _decode_b64url(salt_b64)
        expected = _decode_b64url(hash_b64)
    except Exception:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 210_000)
    return hmac.compare_digest(dk, expected)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode_b64url(part: str) -> bytes:
    padding = "=" * (-len(part) % 4)
    return base64.urlsafe_b64decode(part + padding)


class LoginRequest(BaseModel):
    email: str
    password: str


class SignupRequest(BaseModel):
    name: str
    email: str
    password: str


class AuthUser(BaseModel):
    id: str
    email: str
    name: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUser


def _user_to_auth_user(u: User) -> AuthUser:
    return AuthUser(id=u.id, email=u.email or "", name=u.display_name)


@router.post("/auth/login", response_model=TokenResponse)
def login(req: LoginRequest, db: Session = Depends(get_session)) -> TokenResponse:
    """Validate email+password and issue a bearer token."""
    u = db.execute(text("SELECT * FROM users WHERE email = :e"), {"e": req.email}).mappings().first()
    if u is None:
        raise HTTPException(status_code=401, detail="invalid credentials")
    user = db.get(User, u["id"])
    if user is None or not user.password_hash or not _verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="invalid credentials")
    token = make_token(user.id, user.email or "", user.display_name)
    return TokenResponse(access_token=token, user=_user_to_auth_user(user))


@router.post("/auth/signup", response_model=TokenResponse)
def signup(req: SignupRequest, db: Session = Depends(get_session)) -> TokenResponse:
    """Create a user and issue a bearer token."""
    existing = db.execute(text("SELECT id FROM users WHERE email = :e"), {"e": req.email}).mappings().first()
    if existing is not None:
        raise HTTPException(status_code=409, detail="email already registered")
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        subject=user_id,
        email=req.email,
        display_name=req.name,
        password_hash=_hash_password(req.password),
        status="active",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = make_token(user.id, user.email or "", user.display_name)
    return TokenResponse(access_token=token, user=_user_to_auth_user(user))

