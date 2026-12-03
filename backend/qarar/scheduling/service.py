"""Recurring runs and reports (BR-RPT-04; UC-02 "each business day at 07:00").

A schedule fires a module run **as its owner**: with the owner's roles and data scope, through the same
orchestrator and governance checks as an interactive run. Results land as a draft recommendation for the
owner; recipients get an in-app notification and, if enabled, an e-mailed decision pack.

Times are local to ``QARAR_TIMEZONE``. With ``business_days_only``, a daily schedule skips weekends and
holidays, and a weekly or monthly schedule whose date is not a business day rolls forward to the next one.
"""

from __future__ import annotations

import threading
import time as _time
from datetime import UTC, datetime, time, timedelta
from typing import Any

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core import calendar as cal
from ..core.db import Schedule, session_scope
from ..core.errors import forbidden, not_found
from ..core.security import DEV_DIRECTORY, Principal, Role
from ..core.util import new_id, utcnow
from ..scenarios.schema import ModuleKey, ProblemIn, RunIn


class ScheduleIn(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    module: ModuleKey
    parameters: dict[str, Any] = Field(default_factory=dict)
    scenario_ref: str | None = None
    frequency: str = Field(pattern="^(daily|weekly|monthly)$")
    at_time: str = Field("07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: int | None = Field(None, ge=0, le=6)
    day_of_month: int | None = Field(None, ge=0, le=28, description="0 = first business day")
    business_days_only: bool = True
    send_report: bool = True
    recipients: list[str] = Field(default_factory=list, max_length=50)
    enabled: bool = True

    @model_validator(mode="after")
    def _timing(self) -> ScheduleIn:
        if self.frequency == "weekly" and self.weekday is None:
            raise ValueError("weekly schedules need a weekday (0 = Monday)")
        return self


def _matches(sch: Schedule, d) -> bool:
    if sch.frequency == "daily":
        return True
    if sch.frequency == "weekly":
        return d.weekday() == sch.weekday
    if sch.day_of_month in (None, 0):
        return d.day == 1
    return d.day == sch.day_of_month


def compute_next(s: Session, sch: Schedule, after: datetime) -> datetime:
    """First fire time strictly after ``after`` (aware), returned in UTC."""
    tz = cal.tz()
    after_l = after.astimezone(tz)
    hh, mm = (int(x) for x in sch.at_time.split(":"))
    d = after_l.date() - timedelta(days=7)  # a rolled-forward date may come from a nominal date a few days back
    for _ in range(800):
        if _matches(sch, d):
            eff = d
            if sch.business_days_only:
                if sch.frequency == "daily" and not cal.is_business_day(s, d):
                    d += timedelta(days=1)
                    continue
                eff = cal.next_business_day(s, d)
            cand = datetime.combine(eff, time(hh, mm), tz)
            if cand > after_l:
                return cand.astimezone(UTC)
        d += timedelta(days=1)
    raise ValueError("no fire time found within two years")


def owner_principal(sch: Schedule) -> Principal:
    return Principal(sch.owner, sch.owner, frozenset(Role(r) for r in sch.owner_roles if r in Role._value2member_map_),
                     frozenset(sch.owner_institutions or ["*"]))


def create(s: Session, p: Principal, body: ScheduleIn) -> Schedule:
    sch = Schedule(id=new_id("sch"), owner=p.username, owner_roles=sorted(r.value for r in p.roles),
                   owner_institutions=sorted(p.institutions), **body.model_dump())
    sch.next_run_at = compute_next(s, sch, utcnow()) if sch.enabled else None
    s.add(sch)
    s.flush()
    audit.record(s, p.username, "schedule.created", "schedule", sch.id, body.model_dump())
    return sch


def get(s: Session, sid: str) -> Schedule:
    sch = s.get(Schedule, sid)
    if sch is None:
        raise not_found("schedule", sid)
    return sch


def _check_owner(p: Principal, sch: Schedule) -> None:
    if sch.owner != p.username and Role.ADMIN not in p.roles:
        raise forbidden("Only the schedule owner or an administrator can change it")


def set_enabled(s: Session, p: Principal, sid: str, enabled: bool) -> Schedule:
    sch = get(s, sid)
    _check_owner(p, sch)
    sch.enabled = enabled
    sch.next_run_at = compute_next(s, sch, utcnow()) if enabled else None
    audit.record(s, p.username, "schedule.enabled" if enabled else "schedule.disabled", "schedule", sid)
    return sch


def delete(s: Session, p: Principal, sid: str) -> None:
    sch = get(s, sid)
    _check_owner(p, sch)
    s.delete(sch)
    audit.record(s, p.username, "schedule.deleted", "schedule", sid)


def fire(s: Session, sch: Schedule, *, manual_by: str | None = None) -> str:
    """Create the run as the owner; the caller dispatches it after commit."""
    from ..runs import service as runs

    owner = owner_principal(sch)
    body = RunIn(problem=ProblemIn(module=sch.module, scenario_ref=sch.scenario_ref, parameters=sch.parameters),
                 mode="batch", monte_carlo_paths=10_000, seed=int(utcnow().strftime("%Y%m%d")))
    run = runs.create_run(s, owner, body)
    run.solver = {**(run.solver or {}), "schedule_id": sch.id}
    sch.last_run_at, sch.last_run_id = utcnow(), run.id
    if not manual_by:
        sch.next_run_at = compute_next(s, sch, utcnow())
    audit.record(s, manual_by or "scheduler", "schedule.fired", "schedule", sch.id, {"run_id": run.id, "manual": bool(manual_by)})
    return run.id


SYSTEM_JOBS = {"model_monitoring": "06:15", "audit_anchor": "23:55"}  # local time, once per day


def system_jobs(now: datetime | None = None, *, force: str | None = None) -> dict[str, Any]:
    """Run daily platform jobs that are due (or ``force`` one by name). Failures are audited, never raised."""
    from ..audit import anchors
    from ..core.db import SystemJob
    from ..registry import monitoring

    local = (now or utcnow()).astimezone(cal.tz())
    day = local.date().isoformat()
    done: dict[str, Any] = {}
    for name, at in SYSTEM_JOBS.items():
        if force and name != force:
            continue
        with session_scope() as s:
            job = s.get(SystemJob, name) or SystemJob(name=name)
            due = force == name or (job.last_run_day != day and local.strftime("%H:%M") >= at)
            if not due:
                continue
            try:
                if name == "model_monitoring":
                    res = monitoring.run_cycle(s, actor="scheduler")
                    summary: dict[str, Any] = {"models": {r["model"]: r["status"] for r in res}}
                else:
                    a = anchors.export(s, day=day)
                    summary = {"events": a["events"], "head_hash": a["head_hash"]}
            except Exception as e:  # noqa: BLE001
                summary = {"error": str(e)[:300]}
                audit.record(s, "scheduler", f"system_job.{name}.failed", "system_job", name, summary)
            job.last_run_day, job.last_result = day, summary
            s.merge(job)
            done[name] = summary
    return done


def tick(now: datetime | None = None) -> list[str]:
    """Fire every enabled schedule that is due, then any daily system job. Returns the run IDs started."""
    from ..notify import service as notify
    from ..runs import service as runs

    now = now or utcnow()
    started: list[str] = []
    with session_scope() as s:
        due = list(s.execute(select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_run_at <= now)).scalars())
        for sch in due:
            try:
                started.append(fire(s, sch))
            except Exception as e:  # noqa: BLE001 - one bad schedule must not stop the others
                sch.next_run_at = compute_next(s, sch, now)
                audit.record(s, "scheduler", "schedule.failed", "schedule", sch.id, {"error": str(e)[:300]})
                notify.notify(s, [sch.owner], "threshold_breach", f"Scheduled run '{sch.name}' could not start: {e}",
                              f"تعذر بدء التشغيل المجدول '{sch.name}'", link="/schedules")
    for rid in started:
        runs.dispatch(rid)
    system_jobs(now)
    return started


def to_dict(sch: Schedule) -> dict[str, Any]:
    nxt = sch.next_run_at
    if nxt is not None and nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=UTC)
    return {"id": sch.id, "name": sch.name, "module": sch.module, "parameters": sch.parameters, "scenario_ref": sch.scenario_ref,
            "frequency": sch.frequency, "at_time": sch.at_time, "weekday": sch.weekday, "day_of_month": sch.day_of_month,
            "business_days_only": sch.business_days_only, "send_report": sch.send_report, "recipients": sch.recipients,
            "owner": sch.owner, "enabled": sch.enabled, "timezone": cal.tz().key,
            "next_run_at": nxt.isoformat() if nxt else None,
            "next_run_local": nxt.astimezone(cal.tz()).isoformat(timespec="minutes") if nxt else None,
            "last_run_at": sch.last_run_at.isoformat() if sch.last_run_at else None, "last_run_id": sch.last_run_id}


DEFAULTS = [
    ("Daily intraday buffer (UC-02)", "M1.buffer", "amal.analyst", dict(frequency="daily", at_time="07:00"),
     ["amal.analyst", "role:approver"], None),
    ("Overnight AML work queue (UC-03)", "M3.triage", "amal.analyst", dict(frequency="daily", at_time="06:30"),
     ["amal.analyst"], None),
    ("Weekly provider-outage drill (UC-01)", "M1.outage_reroute", "omar.overseer", dict(frequency="weekly", weekday=0, at_time="09:00"),
     ["omar.overseer", "role:approver"], "Provider X outage"),
    ("Monthly supervision plan (UC-05)", "M4.schedule", "omar.overseer", dict(frequency="monthly", day_of_month=0, at_time="08:00"),
     ["omar.overseer", "role:approver"], None),
]


def seed(s: Session) -> None:
    if s.execute(select(Schedule).limit(1)).first():
        return
    from ..core.db import Scenario

    for name, module, owner, timing, recipients, scn in DEFAULTS:
        p = DEV_DIRECTORY[owner]
        ref = None
        if scn:
            sc = s.execute(select(Scenario).where(Scenario.name.like(f"{scn}%"))).scalars().first()
            ref = f"{sc.id}@v{sc.version}" if sc else None
        create(s, p, ScheduleIn(name=name, module=module, recipients=recipients, scenario_ref=ref, **timing))


_thread: threading.Thread | None = None


def start(interval_s: float = 30.0) -> None:
    global _thread
    if _thread:
        return

    def loop() -> None:
        while True:
            try:
                tick()
            except Exception:  # noqa: BLE001 - keep the scheduler alive; failures are audited per schedule
                pass
            _time.sleep(interval_s)

    _thread = threading.Thread(target=loop, name="qarar-scheduler", daemon=True)
    _thread.start()
