"""Audit event recording helpers, with a keyed, tamper-evident hash chain.

Every row's ``entry_hash`` is HMAC-SHA256 under the chain key over a
canonical serialization of ``(prev_hash, repository_id, event_type, timestamp,
actor, details)``, and ``prev_hash`` is the previous event's ``entry_hash`` for
the same repository (64 zeros for the first event of a repository). Editing,
deleting or inserting a row therefore breaks every later hash, and
:func:`verify_chain` reports the first broken link instead of quietly
returning the stored rows.

The key lives outside the database (see :mod:`autofix_os.audit.chain_key`),
and the anchor below is keyed as well, so a writer who can rewrite the
database but does not hold the key can produce neither a valid chain nor a
valid anchor.

The honest limit: the chain is tamper-evident against a database writer *who
does not hold the key*. A writer on the same OS account who can read the key
file can still forge it. The key is a secret, not a signature: nothing here
shows *who* wrote an event, only that the rows were written by somebody who
had the key and have not been edited since. The anchor catches *loss* -- a
deleted tail or a wiped table -- which no per-row hash can see.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Column, Integer, MetaData, String, Table, delete, insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from autofix_os.audit.chain_key import active_key, load_keys
from autofix_os.db.models import AuditEvent

#: ``prev_hash`` of the first event in a repository's chain.
GENESIS_HASH = "0" * 64

#: The chain's verification states. ``unverifiable`` is not ``broken``: it
#: means the chain could not be checked at all, because the key is missing.
CHAIN_STATE_OK = "ok"
CHAIN_STATE_BROKEN = "broken"
CHAIN_STATE_UNVERIFIABLE = "unverifiable"

#: Why a chain cannot be verified at all.
MISSING_KEY_REASON = "the chain key is missing, so the chain cannot be verified"

#: The chain anchor: the recorded state of a repository's chain, kept
#: *outside* the event table. A hash chain alone cannot see a deleted tail --
#: every remaining row still links to its predecessor -- so the event count
#: and the head hash are recorded next to it and compared on every
#: verification.
#:
#: The table is declared with its own metadata on purpose: the ORM metadata
#: describes the Alembic-managed schema, and a table that is not part of it
#: must not turn up in the schema comparison.
_anchor_metadata = MetaData()

audit_heads = Table(
    "audit_heads",
    _anchor_metadata,
    Column("repository_id", String(64), primary_key=True),
    Column("event_count", Integer, nullable=False),
    Column("head_hash", String(64), nullable=False),
)

#: Serializes the monotonic timestamp assignment within this process. The chain
#: order is "last inserted event"; see the note in :func:`record_event` for the
#: single-writer assumption that makes that order sound across processes.
_TIMESTAMP_LOCK = threading.Lock()
_last_timestamp: datetime | None = None


def _timestamp_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


def _next_timestamp() -> datetime:
    """UTC, naive (matching the ``DateTime`` column), strictly increasing.

    Strict monotonicity keeps ``ORDER BY timestamp`` identical to insertion
    order even when two events land in the same clock tick, which is what makes
    the link comparison deterministic.
    """
    global _last_timestamp
    now = datetime.now(UTC).replace(tzinfo=None)
    with _TIMESTAMP_LOCK:
        if _last_timestamp is not None and now <= _last_timestamp:
            now = _last_timestamp + timedelta(microseconds=1)
        _last_timestamp = now
    return now


def canonical_entry_payload(
    prev_hash: str,
    repository_id: str,
    event_type: str,
    timestamp: Any,
    actor: str | None,
    details: str | None,
) -> bytes:
    """Canonical bytes hashed for one event. Field order and encoding are fixed."""
    payload = [
        prev_hash,
        repository_id,
        event_type,
        _timestamp_text(timestamp),
        actor,
        details,
    ]
    return json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=False
    ).encode("utf-8")


def compute_entry_hash(
    prev_hash: str,
    repository_id: str,
    event_type: str,
    timestamp: Any,
    actor: str | None,
    details: str | None,
    key: bytes | None = None,
) -> str:
    """HMAC-SHA256 of the canonical payload, under the chain key.

    Without an explicit key the active chain key is used, so a caller that
    only wants to recompute a hash does not have to know where the key lives.
    """
    if key is None:
        key = active_key()
    return hmac.new(
        key,
        canonical_entry_payload(prev_hash, repository_id, event_type, timestamp, actor, details),
        hashlib.sha256,
    ).hexdigest()


def canonical_anchor_payload(repository_id: str, event_count: int, head_hash: str) -> bytes:
    """Canonical bytes signed for the chain anchor."""
    payload = ["audit_anchor", repository_id, str(int(event_count)), head_hash]
    return json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=False
    ).encode("utf-8")


def compute_anchor_hash(key: bytes, repository_id: str, event_count: int, head_hash: str) -> str:
    """The keyed hash of the chain state recorded outside the event table.

    The anchor stores this instead of the plain head hash, so a writer who
    can rewrite the database but does not hold the key cannot adjust the
    anchor to match a chain they rewrote.
    """
    return hmac.new(
        key,
        canonical_anchor_payload(repository_id, event_count, head_hash),
        hashlib.sha256,
    ).hexdigest()


@dataclass(frozen=True)
class AuditAnchor:
    """The recorded state of one repository's audit chain."""

    repository_id: str
    event_count: int
    #: The keyed hash of ``(repository_id, event_count, chain head)``.
    head_hash: str


def _ensure_anchor_table(db: Session) -> None:
    """Create the anchor table when it does not exist yet.

    The table is not part of the ORM metadata, so it is created on demand
    rather than by the schema; it is created through the session's own
    connection, so it joins the event's transaction instead of competing
    with it for the database write lock.
    """
    audit_heads.create(bind=db.connection(), checkfirst=True)


def _write_anchor(
    db: Session,
    repository_id: str,
    event_count: int,
    head_hash: str,
    key: bytes,
) -> None:
    """Record the chain state of *repository_id* in the event's transaction.

    The anchor is written through the same session as the event, so it
    commits with it: there is no window in which the event exists without its
    anchor, and a rolled-back event leaves no anchor behind.

    What it stores is the *keyed* hash of the chain state, not the plain head
    hash: a writer who can rewrite the database but does not hold the key
    cannot adjust the anchor to match a chain they rewrote.
    """
    _ensure_anchor_table(db)
    db.execute(delete(audit_heads).where(audit_heads.c.repository_id == repository_id))
    db.execute(
        insert(audit_heads).values(
            repository_id=repository_id,
            event_count=int(event_count),
            head_hash=compute_anchor_hash(key, repository_id, event_count, head_hash),
        )
    )


def read_anchor(db: Session, repository_id: str) -> AuditAnchor | None:
    """The recorded chain state of *repository_id*, if there is one."""
    try:
        row = db.execute(
            select(audit_heads.c.event_count, audit_heads.c.head_hash).where(
                audit_heads.c.repository_id == repository_id
            )
        ).first()
    except OperationalError:
        # No anchor table (yet): there is nothing to compare the chain to.
        return None
    if row is None:
        return None
    return AuditAnchor(
        repository_id=repository_id,
        event_count=int(row[0]),
        head_hash=str(row[1]),
    )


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
    """Append one event and link it to the repository's previous event.

    The row is inserted (``flush``) *before* the tail is read, so the ordering
    comes from the database transaction, not from a separate application lock.

    ``ponytail:`` this is sound on SQLite because it allows one writer: the
    flush takes the write transaction, and a second writer blocks until this
    transaction commits, so two concurrent writers cannot read the same tail.
    On a multi-writer database (Postgres/MySQL) the tail read needs a row lock
    (``SELECT ... FOR UPDATE`` on a per-repository head row) or an advisory
    lock; without it two writers can fork the chain. A fork is *detected* by
    :func:`verify_chain` (the second event's ``prev_hash`` no longer matches),
    never silently accepted.
    """
    details_json = json.dumps(details) if details is not None else None
    # The chain key is fetched once per event; it never reaches the database.
    key = active_key()
    event = AuditEvent(
        repository_id=repository_id,
        analysis_run_id=analysis_run_id,
        repair_attempt_id=repair_attempt_id,
        event_type=event_type,
        timestamp=_next_timestamp(),
        actor=actor,
        details=details_json,
    )
    db.add(event)
    db.flush()
    previous = (
        db.query(AuditEvent)
        .filter(
            AuditEvent.repository_id == repository_id,
            AuditEvent.id != event.id,
        )
        .order_by(AuditEvent.timestamp.desc(), AuditEvent.id.desc())
        .first()
    )
    prev_hash = (
        previous.entry_hash
        if previous is not None and previous.entry_hash
        else GENESIS_HASH
    )
    event.prev_hash = prev_hash
    event.entry_hash = compute_entry_hash(
        prev_hash,
        repository_id,
        event_type,
        event.timestamp,
        actor,
        details_json,
        key,
    )
    db.flush()
    # The anchor is written in the same transaction as the event: it is what
    # makes a deleted tail or a wiped table visible later.
    event_count = (
        db.query(AuditEvent).filter(AuditEvent.repository_id == repository_id).count()
    )
    _write_anchor(db, repository_id, event_count, str(event.entry_hash), key)
    db.flush()
    return event


@dataclass(frozen=True)
class AuditChainVerification:
    """Outcome of walking one repository's chain."""

    ok: bool
    repository_id: str | None = None
    event_count: int = 0
    hashed_count: int = 0
    legacy_count: int = 0
    first_broken_event_id: str | None = None
    first_broken_index: int | None = None
    reason: str | None = None
    head_hash: str | None = None
    #: The chain state recorded outside the event table, when there is one.
    anchor_event_count: int | None = None
    anchor_head_hash: str | None = None
    #: ``ok`` | ``broken`` | ``unverifiable``. A chain that could not be
    #: checked at all (the key is missing) is ``unverifiable``, never a pass.
    state: str = CHAIN_STATE_OK

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "state": self.state,
            "repository_id": self.repository_id,
            "event_count": self.event_count,
            "hashed_count": self.hashed_count,
            "legacy_count": self.legacy_count,
            "first_broken_event_id": self.first_broken_event_id,
            "first_broken_index": self.first_broken_index,
            "reason": self.reason,
            "head_hash": self.head_hash,
            "anchor_event_count": self.anchor_event_count,
            "anchor_head_hash": self.anchor_head_hash,
        }


def _row_value(row: Any, key: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(key)
    return getattr(row, key, None)


def _broken(
    rows: list[Any],
    index: int,
    reason: str,
    *,
    repository_id: str | None,
    legacy: int,
    hashed: int,
) -> AuditChainVerification:
    return AuditChainVerification(
        ok=False,
        state=CHAIN_STATE_BROKEN,
        repository_id=repository_id,
        event_count=len(rows),
        hashed_count=hashed,
        legacy_count=legacy,
        first_broken_event_id=str(_row_value(rows[index], "id") or index),
        first_broken_index=index,
        reason=reason,
        head_hash=None,
    )


def _apply_anchor(
    result: AuditChainVerification,
    anchor: AuditAnchor | None,
    keys: Sequence[bytes],
) -> AuditChainVerification:
    """Compare the chain with the state recorded outside the event table.

    A chain that is already broken keeps its own, more precise complaint: the
    anchor only says that something is missing, the broken link says what.
    """
    if anchor is None:
        return result
    anchored = replace(
        result,
        anchor_event_count=anchor.event_count,
        anchor_head_hash=anchor.head_hash,
    )
    if not result.ok:
        return anchored
    if anchor.event_count != result.event_count:
        return replace(
            anchored,
            ok=False,
            state=CHAIN_STATE_BROKEN,
            reason=(
                f"the anchor recorded {anchor.event_count} event(s) but the table holds "
                f"{result.event_count}: rows were deleted or the table was wiped"
            ),
        )
    repository_id = result.repository_id or ""
    expected = {
        compute_anchor_hash(key, repository_id, anchor.event_count, result.head_hash or "")
        for key in keys
    }
    if anchor.head_hash not in expected:
        return replace(
            anchored,
            ok=False,
            state=CHAIN_STATE_BROKEN,
            reason=(
                "the anchor does not match the chain state: the anchor was rewritten, or "
                "rows were deleted and the recorded event count was adjusted"
            ),
        )
    return anchored


def verify_chain_rows(
    rows: Iterable[Any],
    *,
    repository_id: str | None = None,
    anchor: AuditAnchor | None = None,
    keys: Sequence[bytes] | None = None,
) -> AuditChainVerification:
    """Walk a repository's ordered events and report the first broken link.

    Each row may be an :class:`AuditEvent` or a mapping with the same column
    names, so the doctor check can verify a raw SQLite read without building an
    ORM session. Rows are sorted the same way :func:`record_event` appends them
    (timestamp, then id), which keeps the result independent of caller order.

    Rows with ``entry_hash IS NULL`` are a *legacy prefix*: they predate the
    chain and cannot be verified. They are counted and never treated as a pass.
    An unhashed row *after* the chain started is a break, because it means a row
    was inserted or restored without being linked.

    ``anchor`` is the chain state recorded outside the event table. When it is
    given, a table that no longer matches it (a deleted tail, a wiped table)
    is reported as not ok.

    ``keys`` are the keys the chain accepts (see
    :mod:`autofix_os.audit.chain_key`); the active one is tried first and a
    rotated chain still verifies with the key it was written under. Without any
    key the chain cannot be checked at all, which is reported as
    ``unverifiable`` -- never as a pass.
    """
    accepted = list(keys) if keys is not None else load_keys()
    ordered = sorted(
        list(rows),
        key=lambda row: (
            _timestamp_text(_row_value(row, "timestamp")),
            str(_row_value(row, "id") or ""),
        ),
    )
    expected_prev = GENESIS_HASH
    started = False
    head: str | None = None
    legacy = 0
    hashed = 0

    if not accepted:
        return AuditChainVerification(
            ok=False,
            state=CHAIN_STATE_UNVERIFIABLE,
            repository_id=repository_id,
            event_count=len(ordered),
            reason=MISSING_KEY_REASON,
        )

    for index, row in enumerate(ordered):
        entry_hash = _row_value(row, "entry_hash")
        event_id = str(_row_value(row, "id") or index)
        if not entry_hash:
            if started:
                return _broken(
                    ordered,
                    index,
                    f"event {event_id} has no entry_hash after the chain started",
                    repository_id=repository_id,
                    legacy=legacy,
                    hashed=hashed,
                )
            legacy += 1
            continue

        prev_hash = _row_value(row, "prev_hash")
        if prev_hash != expected_prev:
            return _broken(
                ordered,
                index,
                (
                    f"event {event_id} links to prev_hash={prev_hash or '<null>'} but the "
                    f"previous entry_hash is {expected_prev}"
                ),
                repository_id=repository_id,
                legacy=legacy,
                hashed=hashed,
            )

        recomputed = {
            compute_entry_hash(
                str(prev_hash),
                str(_row_value(row, "repository_id") or ""),
                str(_row_value(row, "event_type") or ""),
                _row_value(row, "timestamp"),
                _row_value(row, "actor"),
                _row_value(row, "details"),
                key,
            )
            for key in accepted
        }
        if entry_hash not in recomputed:
            return _broken(
                ordered,
                index,
                f"event {event_id} content does not match its entry_hash",
                repository_id=repository_id,
                legacy=legacy,
                hashed=hashed,
            )

        started = True
        hashed += 1
        head = str(entry_hash)
        expected_prev = str(entry_hash)

    return _apply_anchor(
        AuditChainVerification(
            ok=True,
            state=CHAIN_STATE_OK,
            repository_id=repository_id,
            event_count=len(ordered),
            hashed_count=hashed,
            legacy_count=legacy,
            head_hash=head,
        ),
        anchor,
        accepted,
    )


def verify_chain(db: Session, repository_id: str) -> AuditChainVerification:
    """Verify one repository's chain. ``ok`` is False at the first broken link."""
    events = (
        db.query(AuditEvent)
        .filter(AuditEvent.repository_id == repository_id)
        .all()
    )
    return verify_chain_rows(
        events,
        repository_id=repository_id,
        anchor=read_anchor(db, repository_id),
    )
