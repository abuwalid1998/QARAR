"""notify-svc: in-app notifications and e-mail (BR-CORE-13).

Events: run completed, approval request, decision taken, scheduled report ready, threshold breach.
Notifications may address a user or a role (``role:approver``); role addresses fan out to every known user
holding that role. E-mail goes to an outbox; a sender thread delivers it through the client's internal SMTP
relay when ``QARAR_SMTP_HOST`` is set, so no message ever leaves through a third-party service (GOV-05).
"""

from __future__ import annotations

import smtplib
import threading
import time
from email.message import EmailMessage
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import EmailOutbox, KnownUser, Notification, session_scope
from ..core.security import DEV_DIRECTORY, Principal
from ..core.util import utcnow


def remember(s: Session, p: Principal, email: str | None = None) -> None:
    ku = s.get(KnownUser, p.username)
    roles = sorted(r.value for r in p.roles)
    if ku is None:
        s.add(KnownUser(username=p.username, display_name=p.display_name, email=email, roles=roles))
    else:
        ku.display_name, ku.roles, ku.last_seen = p.display_name, roles, utcnow()
        ku.email = email or ku.email


def seed_dev_users(s: Session) -> None:
    for p in DEV_DIRECTORY.values():
        if s.get(KnownUser, p.username) is None:
            s.add(KnownUser(username=p.username, display_name=p.display_name, email=f"{p.username}@qarar.invalid",
                            roles=sorted(r.value for r in p.roles)))


def resolve(s: Session, addresses: list[str]) -> list[KnownUser]:
    users: dict[str, KnownUser] = {}
    known = list(s.execute(select(KnownUser)).scalars())
    for a in addresses:
        if a.startswith("role:"):
            role = a[5:]
            for u in known:
                if role in (u.roles or []):
                    users[u.username] = u
        else:
            u = next((k for k in known if k.username == a), None)
            users[a] = u or KnownUser(username=a, display_name=a, email=None, roles=[])
    return list(users.values())


def notify(s: Session, addresses: list[str], kind: str, title_en: str, title_ar: str, *, link: str | None = None,
           data: dict[str, Any] | None = None, email: bool = True, exclude: set[str] | None = None,
           attachment_run_id: str | None = None) -> int:
    n = 0
    base = get_settings().public_url.rstrip("/")
    for u in resolve(s, addresses):
        if exclude and u.username in exclude:
            continue
        s.add(Notification(username=u.username, kind=kind, title_en=title_en, title_ar=title_ar, link=link, data=data or {}))
        n += 1
        if email and u.email:
            body = f"{title_en}\n{title_ar}\n\n{base}{link or ''}\n\n— QARAR (internal, confidential)"
            s.add(EmailOutbox(to_addr=u.email, subject=f"[QARAR] {title_en}", body=body, attachment_run_id=attachment_run_id))
    s.flush()
    return n


def for_user(s: Session, p: Principal, unread_only: bool = False, limit: int = 50) -> list[Notification]:
    q = select(Notification).where(Notification.username == p.username).order_by(Notification.id.desc()).limit(limit)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    return list(s.execute(q).scalars())


def mark_read(s: Session, p: Principal, ids: list[int] | None) -> int:
    q = update(Notification).where(Notification.username == p.username, Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_(ids))
    return s.execute(q.values(read_at=utcnow())).rowcount or 0


def to_dict(n: Notification) -> dict[str, Any]:
    return {"id": n.id, "kind": n.kind, "title_en": n.title_en, "title_ar": n.title_ar, "link": n.link, "data": n.data,
            "created_at": n.created_at.isoformat(), "read": n.read_at is not None}


# ----------------------------------------------------------------------------------------- e-mail sender
def _attachment(run_id: str) -> tuple[bytes, str] | None:
    from ..decisions import service as decisions
    from ..reports import service as reports
    from ..runs import service as runs
    from ..core.db import Recommendation

    with session_scope() as s:
        run = runs.get_run(s, run_id)
        if not run.results:
            return None
        rec = s.execute(select(Recommendation).where(Recommendation.run_id == run_id)).scalar_one_or_none()
        rd = decisions.to_dict(s, rec) if rec else None
        data = {**runs.run_summary(run), "results": run.results}
    return reports.decision_pack_docx(data, rd, "scheduled report"), f"QARAR-{run_id}.docx"


def send_pending(max_batch: int = 20) -> int:
    st = get_settings()
    if not st.smtp_host:
        return 0
    with session_scope() as s:
        batch = [(m.id, m.to_addr, m.subject, m.body, m.attachment_run_id) for m in s.execute(
            select(EmailOutbox).where(EmailOutbox.status == "queued", EmailOutbox.attempts < 5).limit(max_batch)).scalars()]
    sent = 0
    for mid, to, subj, body, run_id in batch:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = st.smtp_from, to, subj
        msg.set_content(body)
        err = None
        try:
            if run_id and (att := _attachment(run_id)):
                msg.add_attachment(att[0], maintype="application", subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
                                   filename=att[1])
            with smtplib.SMTP(st.smtp_host, st.smtp_port, timeout=10) as smtp:
                if st.smtp_starttls:
                    smtp.starttls()
                smtp.send_message(msg)
            sent += 1
        except Exception as e:  # noqa: BLE001 - recorded for retry
            err = str(e)[:500]
        with session_scope() as s:
            m = s.get(EmailOutbox, mid)
            m.attempts += 1
            if err:
                m.last_error, m.status = err, "failed" if m.attempts >= 5 else "queued"
            else:
                m.status, m.sent_at = "sent", utcnow()
    return sent


_sender: threading.Thread | None = None


def start_sender(interval_s: float = 30.0) -> None:
    global _sender
    if _sender or not get_settings().smtp_host:
        return

    def loop() -> None:
        while True:
            try:
                send_pending()
            except Exception:  # noqa: BLE001 - keep the daemon alive
                pass
            time.sleep(interval_s)

    _sender = threading.Thread(target=loop, name="qarar-mailer", daemon=True)
    _sender.start()
