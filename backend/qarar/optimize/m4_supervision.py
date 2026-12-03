"""M4 Supervisory Planning Optimizer (B3.4): 12-month inspection calendar with OR-Tools CP-SAT.

max  sum R_b delta_m y_{b,m,e} - mu sum |y_{b,m,e} - y_prev_{b,m,e}|
s.t. sum_{m,e} y_{b,m,e} <= 1                              for all b
     sum_{m in W_b} sum_e y_{b,m,e} = 1                    for all b with a mandatory cycle due
     sum_b d_b y_{b,m,e} <= Cap_{e,m}                      for all e, m
     y_{b,m,e} = 0  if team e lacks a required skill for b

Capacity is applied as the reference model intends for on-site work: an inspection of b by team e occupies
the whole team for D_{b,e} = ceil(d_b / Cap_e) consecutive months, and a team runs one inspection at a time
(no overlap). Within each busy month the team uses d_b / D_{b,e} <= Cap_e examiner-days, so the B3.4
capacity constraint holds by construction.

Because y_prev is a constant 0/1, |y - y_prev| is linear: y when y_prev = 0, (1 - y) when y_prev = 1,
so no auxiliary variables are needed.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pandas as pd
from ortools.sat.python import cp_model

from ..core.config import get_settings
from .common import SolverPolicy

SCALE = 100
MONTHS = 12


def mandatory_window(months_since: int, cycle: int, months: int = MONTHS, catch_up: int = 3) -> list[int] | None:
    """Months (0-based) in which the inspection must start to meet the regulatory cycle, or None.
    Institutions already overdue must be inspected within the first ``catch_up`` months."""
    due_in = cycle - months_since  # months until the cycle expires
    if due_in >= months:
        return None
    last = min(months - 1, max(catch_up - 1, due_in))
    return list(range(0, last + 1))


def plan(insts: pd.DataFrame, teams: pd.DataFrame, *, discount: float = 0.04, mu: float = 5.0,
         previous: dict[str, tuple[int, str]] | None = None, frozen_months: int = 0,
         min_risk_discretionary: float = 35.0, targeted_days_factor: float = 0.4,
         policy: SolverPolicy | None = None, seed: int = 0) -> dict[str, Any]:
    """``previous`` maps institution -> (month, team) of the approved plan, used when re-planning (BR-SUP-04).
    Months < ``frozen_months`` are already executed and kept exactly. Institutions with no mandatory cycle
    due are only candidates when their risk score reaches ``min_risk_discretionary``. Targeted inspections
    (BR-SUP-05) take ``targeted_days_factor`` of a full inspection's examiner-days."""
    policy = policy or SolverPolicy()
    previous = previous or {}
    original = insts
    insts = insts.copy()
    scopes = {r.institution_id: recommend_scope(insts.loc[i]) for i, r in insts.iterrows()}
    insts["scope_type"] = insts.institution_id.map(lambda b: scopes[b]["type"])
    insts["exam_days"] = [int(round(d * (1.0 if scopes[b]["type"] == "full" else targeted_days_factor)))
                          for b, d in zip(insts.institution_id, insts.exam_days)]
    ins = insts.set_index("institution_id")
    tm = teams.set_index("team_id")
    B, E, M = list(ins.index), list(tm.index), range(MONTHS)
    can = {(b, e): set(ins.at[b, "required_skills"]) <= set(tm.at[e, "skills"]) for b in B for e in E}
    windows = {b: mandatory_window(int(ins.at[b, "months_since_inspection"]), int(ins.at[b, "cycle_months"])) for b in B}
    candidate = {b: windows[b] is not None or float(ins.at[b, "risk_score"]) >= min_risk_discretionary
                 or b in previous for b in B}
    model = cp_model.CpModel()
    y = {(b, m, e): model.new_bool_var(f"y_{b}_{m}_{e}") for b in B for m in M for e in E
         if can[b, e] and candidate[b]}
    for b in B:
        model.add(sum(y[b, m, e] for m in M for e in E if (b, m, e) in y) <= 1)
        w = windows[b]
        if w is not None:
            model.add(sum(y[b, m, e] for m in w for e in E if (b, m, e) in y) == 1)
    dur = {(b, e): max(1, math.ceil(int(ins.at[b, "exam_days"]) / int(tm.at[e, "days_per_month"]))) for b in B for e in E}
    for (b, m, e) in list(y):
        if m + dur[b, e] > MONTHS:  # must finish inside the planning year
            model.add(y[b, m, e] == 0)
    for e in E:
        for t in M:
            busy = [y[b, m, e] for (b, m, ee) in y if ee == e and m <= t < m + dur[b, e]]
            if len(busy) > 1:
                model.add(sum(busy) <= 1)
    for b, (pm, pe) in previous.items():
        if pm < frozen_months and (b, pm, pe) in y:
            model.add(y[b, pm, pe] == 1)
    obj = []
    for (b, m, e), v in y.items():
        coef = float(ins.at[b, "risk_score"]) * (1 - discount) ** m
        if previous:
            coef += mu if previous.get(b) == (m, e) else -mu
        obj.append(int(round(coef * SCALE)) * v)
    const = sum(mu for b in previous) if previous else 0.0  # constant part of |y - y_prev|
    model.maximize(sum(obj))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = policy.remaining()
    solver.parameters.max_memory_in_mb = get_settings().solver_max_memory_mb
    solver.parameters.relative_gap_limit = policy.mip_gap
    solver.parameters.num_workers = 4
    solver.parameters.interleave_search = True  # deterministic multi-worker search (NFR-T-10)
    solver.parameters.random_seed = seed
    t0 = time.perf_counter()
    st = solver.solve(model)
    status = {cp_model.OPTIMAL: "optimal", cp_model.FEASIBLE: "feasible", cp_model.INFEASIBLE: "infeasible"}.get(st, "error")
    solve: dict[str, Any] = {"status": status, "solver": "or-tools cp-sat", "solve_time_s": round(time.perf_counter() - t0, 4)}
    mand = [b for b in B if windows[b] is not None]
    res: dict[str, Any] = {"solve": solve, "mandatory_due": len(mand)}
    if status not in ("optimal", "feasible"):
        need = sum(int(ins.at[b, "exam_days"]) for b in mand)
        res["explanation"] = {"reason": "Mandatory cycles cannot all be met with current examiner capacity/skills.",
                              "mandatory_exam_days": need,
                              "capacity_days": int(teams.days_per_month.sum() * MONTHS)}
        return res
    obj_v, bound = solver.objective_value / SCALE - const, solver.best_objective_bound / SCALE - const
    solve |= {"objective": round(obj_v, 3), "mip_gap": round(abs(bound - obj_v) / max(1e-9, abs(obj_v)), 6)}
    chosen = {b: (m, e) for (b, m, e), v in y.items() if solver.value(v)}
    cal = []
    for b in B:
        m_e = chosen.get(b)
        cal.append({"institution_id": b, "type": ins.at[b, "type"], "risk_score": float(ins.at[b, "risk_score"]),
                    "month": m_e[0] if m_e else None, "team_id": m_e[1] if m_e else None,
                    "duration_months": dur[b, m_e[1]] if m_e else None,
                    "exam_days": int(ins.at[b, "exam_days"]), "mandatory": windows[b] is not None,
                    "window_last_month": windows[b][-1] if windows[b] else None,
                    "scope": scopes[b] if m_e else None,
                    "changed_vs_previous": (previous.get(b) != m_e) if previous else None})
    cal.sort(key=lambda r: (r["month"] if r["month"] is not None else 99, -r["risk_score"]))
    total_days = sum(r["exam_days"] for r in cal if r["month"] is not None)
    q75 = insts.risk_score.quantile(0.75)
    top_days = sum(r["exam_days"] for r in cal if r["month"] is not None and r["risk_score"] >= q75)
    util = []
    for e in E:
        for m in M:
            used = sum(int(ins.at[b, "exam_days"]) / dur[b, ee] for b, (mm, ee) in chosen.items()
                       if ee == e and mm <= m < mm + dur[b, ee])
            util.append({"team_id": e, "month": m, "used_days": round(used, 2), "capacity_days": int(tm.at[e, "days_per_month"])})
    res.update({
        "calendar": cal,
        "inspections": len(chosen),
        "examiner_days": total_days,
        "top_quartile_share_of_days": round(top_days / total_days, 4) if total_days else 0.0,
        "mandatory_met": all(chosen.get(b) is not None and chosen[b][0] in windows[b] for b in mand),
        "changes_vs_previous": sum(1 for r in cal if r["changed_vs_previous"]) if previous else None,
        "team_utilisation": util,
        "fixed_cycle_baseline": fixed_cycle_baseline(original, q75, len(chosen)),
    })
    return res


def recommend_scope(row: pd.Series) -> dict[str, Any]:
    """BR-SUP-05: full inspection if composite is weak, otherwise targeted at the weak areas."""
    weak = [k for k in ("capital", "asset_quality", "management", "earnings", "liquidity", "sensitivity", "it_cyber")
            if row.get(f"rating_{k}", 0) >= 4]
    full = float(row.get("composite_rating", 0)) >= 3.0 or len(weak) >= 3
    return {"type": "full" if full else "targeted", "areas": weak or ["general"]}


def fixed_cycle_baseline(insts: pd.DataFrame, q75: float, n: int) -> dict[str, Any]:
    """Status quo: full inspections of whoever is most overdue, regardless of risk, same number of inspections."""
    order = insts.sort_values("months_since_inspection", ascending=False)
    sel = order.head(n)
    days = sel.exam_days.sum()
    top = sel[sel.risk_score >= q75].exam_days.sum()
    return {"top_quartile_share_of_days": round(float(top / days), 4) if days else 0.0}


def check_invariants(res: dict[str, Any], insts: pd.DataFrame, teams: pd.DataFrame) -> list[str]:
    errs = []
    if "calendar" not in res:
        return errs
    cap = dict(zip(teams.team_id, teams.days_per_month))
    for u in res["team_utilisation"]:
        if u["used_days"] > cap[u["team_id"]]:
            errs.append(f"team {u['team_id']} over capacity in month {u['month']}")
    if not res["mandatory_met"]:
        errs.append("a mandatory inspection cycle is not met")
    return errs
