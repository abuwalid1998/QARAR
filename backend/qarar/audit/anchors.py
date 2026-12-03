"""Daily audit anchors exported to WORM storage (GOV-06, B7 "Audit").

The hash chain proves the log was not edited *unless* someone rewrites the whole chain consistently. Anchors close
that gap: each day the head hash, event count and previous anchor are signed (HMAC-SHA-256 with the anchor key from
Vault/HSM) and written to write-once storage, either a directory (files made read-only; mount it on WORM-capable
storage) or an S3-compatible bucket with Object Lock in COMPLIANCE mode for the retention period (10 years by
default). Verification recomputes the chain up to each anchor's event count and compares hashes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import AuditEvent
from ..core.util import canonical_json, utcnow
from . import service as audit

_s3_client: Any = None  # tests inject a fake; production builds a boto3 client lazily


def _sign(body: dict[str, Any]) -> str:
    return hmac.new(get_settings().anchor_key.encode(), canonical_json(body).encode(), hashlib.sha256).hexdigest()


def _dir() -> Path:
    d = Path(get_settings().worm_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_anchors() -> list[dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted(_dir().glob("anchor-*.json"))]


def _chain_head_at(s: Session, n: int) -> str:
    prev = audit.GENESIS
    for i, ev in enumerate(s.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars()):
        if i >= n:
            break
        prev = audit._event_hash(prev, audit._ts(ev.ts), ev.actor, ev.action, ev.entity_type, ev.entity_id, ev.payload)
    return prev


def export(s: Session, *, day: str | None = None) -> dict[str, Any]:
    """Write today's anchor (idempotent per day). Returns the anchor document."""
    st = get_settings()
    day = day or utcnow().date().isoformat()
    path = _dir() / f"anchor-{day}.json"
    if path.exists():
        return json.loads(path.read_text())
    v = audit.verify_chain(s)
    if not v["valid"]:
        raise RuntimeError(f"audit chain is broken at seq {v.get('broken_at_seq')}; refusing to anchor")
    prev = list_anchors()
    body = {"day": day, "events": v["events_checked"], "head_hash": v.get("head_hash"),
            "previous_anchor": prev[-1]["signature"] if prev else None, "generated_at": utcnow().isoformat(),
            "retention_until": (utcnow() + timedelta(days=st.worm_retention_days)).date().isoformat()}
    doc = {**body, "signature": _sign(body)}
    data = json.dumps(doc, indent=2).encode()
    path.write_bytes(data)
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # read-only on the WORM mount
    if st.worm_s3_bucket:
        client = _s3_client
        if client is None:
            import boto3  # optional dependency, present in deployments that use S3 object lock

            client = boto3.client("s3")
        client.put_object(Bucket=st.worm_s3_bucket, Key=f"qarar/audit-anchors/{path.name}", Body=data,
                          ObjectLockMode="COMPLIANCE",
                          ObjectLockRetainUntilDate=datetime.combine(utcnow().date() + timedelta(days=st.worm_retention_days),
                                                                     datetime.min.time(), tzinfo=UTC),
                          ContentType="application/json")
    audit.record(s, "system", "audit.anchor_exported", "audit_anchor", day,
                 {"events": body["events"], "head_hash": body["head_hash"], "s3": bool(st.worm_s3_bucket)})
    return doc


def verify(s: Session) -> dict[str, Any]:
    """Check every anchor's signature, its link to the previous anchor, and that the database chain still produces the
    anchored head hash. A chain rewritten consistently after anchoring is detected here."""
    results, prev_sig, ok = [], None, True
    for a in list_anchors():
        body = {k: v for k, v in a.items() if k != "signature"}
        sig_ok = hmac.compare_digest(_sign(body), a["signature"])
        link_ok = a.get("previous_anchor") == prev_sig
        head_ok = _chain_head_at(s, a["events"]) == a["head_hash"]
        good = sig_ok and link_ok and head_ok
        ok &= good
        results.append({"day": a["day"], "events": a["events"], "signature_valid": sig_ok, "linked": link_ok,
                        "chain_matches": head_ok, "valid": good})
        prev_sig = a["signature"]
    return {"valid": ok, "anchors": results}
