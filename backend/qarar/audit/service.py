"""TS-12 audit-svc: append-only, hash-chained audit log (GOV-06, B7 "Audit").

Each event stores the SHA-256 of the previous event, so altering or removing any past event breaks
every later hash. ``anchor()`` produces the daily anchor hash that is exported to WORM storage.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from ..core.db import AuditEvent
from ..core.util import canonical_json, sha256_hex, to_jsonable, utcnow

GENESIS = "0" * 64
# Serialises chain appends: held from the first audit write in a transaction until that transaction
# ends, so two concurrent transactions can never both extend the same head (no forks).
_lock = threading.Lock()


def _on_tx_end(session: Session, transaction: Any) -> None:
    if transaction.parent is None and session.info.pop("audit_lock_held", False):
        _lock.release()


def _acquire(s: Session) -> None:
    if s.info.get("audit_lock_held"):
        return
    _lock.acquire()
    s.info["audit_lock_held"] = True
    if not s.info.get("audit_listener"):
        event.listen(s, "after_transaction_end", _on_tx_end)
        s.info["audit_listener"] = True
    if s.get_bind().dialect.name == "postgresql":  # cross-process guard, released at commit
        s.execute(text("SELECT pg_advisory_xact_lock(7243)"))


def _event_hash(prev_hash: str, ts: str, actor: str, action: str, etype: str, eid: str, payload: Any) -> str:
    return sha256_hex(canonical_json([prev_hash, ts, actor, action, etype, eid, payload]))


def _ts(ts: datetime) -> str:
    ts = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
    return ts.isoformat()


def record(s: Session, actor: str, action: str, entity_type: str, entity_id: str, payload: Any = None) -> AuditEvent:
    payload = to_jsonable(payload or {})
    _acquire(s)
    last = s.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    now = utcnow()
    ts = now.replace(microsecond=(now.microsecond // 1000) * 1000)
    h = _event_hash(prev, _ts(ts), actor, action, entity_type, entity_id, payload)
    ev = AuditEvent(ts=ts, actor=actor, action=action, entity_type=entity_type, entity_id=entity_id,
                    payload=payload, prev_hash=prev, hash=h)
    s.add(ev)
    s.flush()
    return ev


def verify_chain(s: Session) -> dict[str, Any]:
    prev = GENESIS
    n = 0
    for ev in s.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        expected = _event_hash(prev, _ts(ev.ts), ev.actor, ev.action, ev.entity_type, ev.entity_id, ev.payload)
        if ev.prev_hash != prev or ev.hash != expected:
            return {"valid": False, "events_checked": n, "broken_at_seq": ev.seq}
        prev = ev.hash
        n += 1
    return {"valid": True, "events_checked": n, "head_hash": prev}


def anchor(s: Session) -> dict[str, Any]:
    v = verify_chain(s)
    return {"anchor_hash": v.get("head_hash"), "events": v["events_checked"], "valid": v["valid"],
            "generated_at": utcnow().isoformat()}


def query(s: Session, *, actor: str | None = None, entity_id: str | None = None, entity_type: str | None = None,
          action: str | None = None, limit: int = 200) -> list[AuditEvent]:
    q = select(AuditEvent).order_by(AuditEvent.seq.desc())
    if actor:
        q = q.where(AuditEvent.actor == actor)
    if entity_id:
        q = q.where(AuditEvent.entity_id == entity_id)
    if entity_type:
        q = q.where(AuditEvent.entity_type == entity_type)
    if action:
        q = q.where(AuditEvent.action == action)
    return list(s.execute(q.limit(limit)).scalars())
