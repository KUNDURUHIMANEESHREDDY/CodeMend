"""Audit event recording helpers."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.db.models import AuditEvent


def record_event(
    db: Session,
    repository_id: str,
    event_type: str,
    *,
    analysis_run_id: str | None = None,
    repair_attempt_id: str | None = None,
    actor: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        repository_id=repository_id,
        analysis_run_id=analysis_run_id,
        repair_attempt_id=repair_attempt_id,
        event_type=event_type,
        actor=actor,
        details=json.dumps(details) if details is not None else None,
    )
    db.add(event)
    db.flush()
    return event