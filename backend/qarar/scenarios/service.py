"""TS-09 scenario-svc: scenario library with versioning (BR-SCN-01, BR-SCN-07)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core.db import Scenario
from ..core.errors import conflict, forbidden, not_found
from ..core.security import Principal, Role
from ..core.util import new_id
from .schema import ScenarioIn


def create(s: Session, p: Principal, body: ScenarioIn, *, scenario_id: str | None = None, status: str = "draft") -> Scenario:
    if scenario_id:
        latest = s.execute(select(func.max(Scenario.version)).where(Scenario.id == scenario_id)).scalar()
        if latest is None:
            raise not_found("scenario", scenario_id)
        version = latest + 1
    else:
        scenario_id, version = new_id("scn"), 1
    sc = Scenario(id=scenario_id, version=version, name=body.name, description=body.description, status=status,
                  shocks=[sh.model_dump() for sh in body.shocks], owner=p.username, review_date=body.review_date)
    s.add(sc)
    s.flush()
    audit.record(s, p.username, "scenario.created", "scenario", f"{sc.id}@v{sc.version}",
                 {"name": sc.name, "shocks": sc.shocks, "status": status})
    return sc


def latest(s: Session) -> list[Scenario]:
    sub = select(Scenario.id, func.max(Scenario.version).label("v")).group_by(Scenario.id).subquery()
    q = select(Scenario).join(sub, (Scenario.id == sub.c.id) & (Scenario.version == sub.c.v)).order_by(Scenario.created_at.desc())
    return list(s.execute(q).scalars())


def versions(s: Session, scenario_id: str) -> list[Scenario]:
    rows = list(s.execute(select(Scenario).where(Scenario.id == scenario_id).order_by(Scenario.version)).scalars())
    if not rows:
        raise not_found("scenario", scenario_id)
    return rows


def set_status(s: Session, p: Principal, scenario_id: str, version: int, status: str) -> Scenario:
    sc = s.get(Scenario, (scenario_id, version))
    if sc is None:
        raise not_found("scenario", f"{scenario_id}@v{version}")
    if status == "confirmed" and sc.owner != p.username and not p.has(Role.ADMIN):
        raise forbidden("Only the scenario owner confirms a draft")
    if status == "approved" and not p.has(Role.APPROVER):
        raise forbidden("Only approvers can add a scenario to the governed library")
    if status == "approved" and sc.owner == p.username:
        raise forbidden("Maker-checker: the owner cannot approve their own scenario")
    if sc.status == "retired":
        raise conflict("retired scenarios cannot change status")
    sc.status = status
    audit.record(s, p.username, f"scenario.{status}", "scenario", f"{scenario_id}@v{version}")
    return sc


def to_dict(sc: Scenario) -> dict[str, Any]:
    return {"id": sc.id, "version": sc.version, "ref": f"{sc.id}@v{sc.version}", "name": sc.name,
            "description": sc.description, "status": sc.status, "shocks": sc.shocks, "owner": sc.owner,
            "review_date": sc.review_date, "created_at": sc.created_at.isoformat() if sc.created_at else None}


LIBRARY = [
    ScenarioIn(name="Provider X outage — 48 hours", description="UC-01 flagship drill: instant-payment provider X down for 48h",
               shocks=[{"type": "provider_outage", "channel_ids": ["IPS-X"], "start_hour": 0, "duration_hours": 48}]),
    ScenarioIn(name="Dual instant-provider outage — 12 hours", description="Both instant providers down during business hours",
               shocks=[{"type": "provider_outage", "channel_ids": ["IPS-X", "IPS-Y"], "start_hour": 8, "duration_hours": 12},
                       {"type": "payment_spike", "volume_multiplier": 1.2, "payment_types": ["instant_p2p", "wallet_p2m"]}]),
    ScenarioIn(name="Fiscal stress — withheld clearance revenues",
               description="Macro shock with public-sector arrears; PD up across segments",
               shocks=[{"type": "macro_shock", "gdp_pct": -6.0, "unemployment_pp": 4.0, "fiscal_arrears_pct": 40.0},
                       {"type": "pd_lgd_shift", "pd_multiplier": 1.4, "lgd_add": 0.05}]),
    ScenarioIn(name="Deposit run — corporate and less-stable retail",
               shocks=[{"type": "deposit_run", "run_pct_by_segment": {"retail_less_stable": 20, "corporate": 30}, "horizon_days": 5}]),
    ScenarioIn(name="Failure of the largest bank", shocks=[{"type": "institution_failure", "institution_ids": ["BANK01"]}]),
]


def seed_library(s: Session) -> None:
    if s.execute(select(Scenario).limit(1)).first():
        return
    sys = Principal("system", "QARAR library", frozenset({Role.ADMIN}))
    for body in LIBRARY:
        create(s, sys, body, status="approved")
