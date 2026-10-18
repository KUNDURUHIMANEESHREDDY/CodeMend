"""Lease/heartbeat helpers for durable orchestration."""

from __future__ import annotations

from datetime import datetime, timedelta


def now_utc() -> datetime:
    return datetime.now(datetime.UTC)


def lease_expired(lease_expires_at: datetime | None) -> bool:
    if lease_expires_at is None:
        return True
    return lease_expires_at < now_utc()


def new_lease(seconds: int = 60) -> datetime:
    return now_utc() + timedelta(seconds=seconds)
