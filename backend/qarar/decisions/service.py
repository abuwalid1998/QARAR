"""TS-11 decision-svc: maker-checker approvals with 1-3 levels (BR-CORE-07/08, GOV-01, B7 SoD).

Rules enforced in code, not policy:
* Nothing takes effect without a named approver; the Assistant has no tool to approve.
* The maker can never be a checker on the same recommendation; one person signs one level only.
* Validators cannot approve business decisions (role check).
* Overrides (amend) and rejections require a written justification, which is stored.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core.db import Approval, Recommendation, Run
from ..core.errors import conflict, forbidden, not_found, unprocessable
from ..core.security import Principal, Role, require_mfa
from ..core.util import utcnow


def get(s: Session, rec_id: str) -> Recommendation:
    r = s.get(Recommendation, rec_id)
    if r is None:
        raise not_found("recommendation", rec_id)
    return r


def submit(s: Session, p: Principal, rec_id: str, note: str = "") -> Recommendation:
    r = get(s, rec_id)
    if r.maker != p.username:
        raise forbidden("Only the maker who prepared the recommendation can submit it")
    if r.status != "draft":
        raise conflict(f"Only draft recommendations can be submitted (current: {r.status})")
    run = s.get(Run, r.run_id)
    inv = (run.results or {}).get("invariants", {}) if run else {}
    if inv and not inv.get("passed", True):
        raise conflict("Recommendation failed invariant checks and cannot be submitted", errors=inv.get("errors"))
    r.status, r.submitted_at = "pending", utcnow()
    audit.record(s, p.username, "recommendation.submitted", "recommendation", rec_id, {"note": note, "levels": r.levels_required})
    from ..notify import service as notify
    notify.notify(s, ["role:approver"], "approval_request", f"Approval requested: {r.title}", f"طلب موافقة: {r.title}",
                  link=f"/approvals?rec={rec_id}", data={"recommendation_id": rec_id}, exclude={p.username})
    return r


def decide(s: Session, p: Principal, rec_id: str, decision: str, comment: str, override: dict[str, Any] | None) -> Recommendation:
    if not p.has(Role.APPROVER) or Role.VALIDATOR in p.roles:
        raise forbidden("Only approvers can decide; validators cannot approve business decisions")
    require_mfa(p, "Approving, amending or rejecting a recommendation")
    r = get(s, rec_id)
    if r.status != "pending":
        raise conflict(f"Recommendation is not pending approval (current: {r.status})")
    if p.username == r.maker:
        raise forbidden("Segregation of duties: the maker cannot approve their own recommendation")
    prior = list(s.execute(select(Approval).where(Approval.recommendation_id == rec_id)).scalars())
    if any(a.approver == p.username for a in prior):
        raise forbidden("Segregation of duties: one approver signs one level only")
    if decision not in ("approve", "amend", "reject"):
        raise unprocessable("decision must be approve | amend | reject")
    if decision in ("amend", "reject") and len(comment.strip()) < 10:
        raise unprocessable("A written justification (at least 10 characters) is mandatory for overrides and rejections")
    if decision == "amend" and not override:
        raise unprocessable("An amendment must state the overridden values")
    level = r.levels_done + 1
    s.add(Approval(recommendation_id=rec_id, level=level, approver=p.username, decision=decision, comment=comment,
                   override=override if decision == "amend" else None))
    r.levels_done = level
    if decision == "reject":
        r.status = "rejected"
    elif level >= r.levels_required:
        r.status = "amended" if decision == "amend" or any(a.decision == "amend" for a in prior) else "approved"
    audit.record(s, p.username, f"recommendation.{decision}", "recommendation", rec_id,
                 {"level": level, "comment": comment, "override": override, "final_status": r.status, "mfa": p.mfa})
    from ..notify import service as notify
    labels = {"approve": ("approved", "وافق على"), "amend": ("amended", "عدّل"), "reject": ("rejected", "رفض")}[decision]
    notify.notify(s, [r.maker], "decision", f"{p.display_name} {labels[0]} level {level}: {r.title}",
                  f"{p.display_name} {labels[1]} (المستوى {level}): {r.title}", link=f"/approvals?rec={rec_id}",
                  data={"recommendation_id": rec_id, "status": r.status})
    if r.status == "pending":  # next level needed
        notify.notify(s, ["role:approver"], "approval_request", f"Level {level + 1} approval requested: {r.title}",
                      f"مطلوب اعتماد المستوى {level + 1}: {r.title}", link=f"/approvals?rec={rec_id}",
                      exclude={r.maker, p.username} | {a.approver for a in prior})
    return r


def listing(s: Session, status: str | None = None) -> list[Recommendation]:
    q = select(Recommendation).order_by(Recommendation.created_at.desc())
    if status:
        q = q.where(Recommendation.status == status)
    return list(s.execute(q.limit(200)).scalars())


def to_dict(s: Session, r: Recommendation) -> dict[str, Any]:
    approvals = list(s.execute(select(Approval).where(Approval.recommendation_id == r.id).order_by(Approval.level)).scalars())
    return {"id": r.id, "run_id": r.run_id, "module": r.module, "title": r.title, "summary": r.summary, "status": r.status,
            "maker": r.maker, "levels_required": r.levels_required, "levels_done": r.levels_done,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
            "approvals": [{"level": a.level, "approver": a.approver, "decision": a.decision, "comment": a.comment,
                           "override": a.override, "decided_at": a.decided_at.isoformat()} for a in approvals]}
