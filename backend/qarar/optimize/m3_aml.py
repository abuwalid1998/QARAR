"""M3 AML Alert Triage Optimizer (B3.3): selection + assignment with OR-Tools CP-SAT.

max  sum_{j,k} p_j V_j u_j x_{j,k}
s.t. sum_k x_{j,k} <= 1                 for all j
     sum_k x_{j,k}  = 1                 for all j in M   (mandatory: sanctions, PEP, regulator typologies)
     sum_j h_j x_{j,k} <= H_k           for all k        (analyst capacity)
     x_{j,k} <= e_{j,k}                                  (skill, language, conflict of interest)

If mandatory alerts alone cannot fit, the model is infeasible *by design*: QARAR reports the shortfall
in analyst hours and escalates, and never drops a mandatory alert (BR-AML-03).
"""

from __future__ import annotations

import math
import time
from typing import Any

import pandas as pd
from ortools.sat.python import cp_model

from .common import SolverPolicy

SCALE = 1000  # CP-SAT needs integer coefficients


def urgency(sla_hours_left: float, horizon_h: float = 24.0) -> float:
    """u_j rises as the SLA nears: 1 when far away, up to 3 when due inside the planning horizon."""
    return 1.0 + 2.0 * math.exp(-max(sla_hours_left, 0.0) / horizon_h)


def eligibility(alerts: pd.DataFrame, analysts: pd.DataFrame) -> dict[str, list[str]]:
    elig: dict[str, list[str]] = {}
    for a in alerts.itertuples():
        elig[a.alert_id] = [k.analyst_id for k in analysts.itertuples()
                            if a.skill in k.skills and a.language in k.languages and a.customer_id not in k.conflicts]
    return elig


def mandatory_shortfall(alerts: pd.DataFrame, analysts: pd.DataFrame, elig: dict[str, list[str]]) -> dict[str, Any]:
    mand = alerts[alerts.mandatory_flag]
    need = float(mand.effort_hours.sum())
    have = float(analysts.capacity_hours.sum())
    no_one = [a for a in mand.alert_id if not elig[a]]
    return {"mandatory_alerts": int(len(mand)), "mandatory_hours": round(need, 2), "capacity_hours": round(have, 2),
            "shortfall_hours": round(max(0.0, need - have), 2), "mandatory_without_eligible_analyst": no_one}


def triage(alerts: pd.DataFrame, analysts: pd.DataFrame, *, horizon_h: float = 24.0,
           policy: SolverPolicy | None = None, seed: int = 0) -> dict[str, Any]:
    policy = policy or SolverPolicy()
    al = alerts.set_index("alert_id")
    elig = eligibility(alerts, analysts)
    cap = dict(zip(analysts.analyst_id, analysts.capacity_hours))
    hours = {j: int(round(float(al.at[j, "effort_hours"]) * 10)) for j in al.index}  # tenths of an hour
    ups = {j: urgency(float(al.at[j, "sla_hours_left"]), horizon_h) for j in al.index}
    value = {j: float(al.at[j, "p_suspicious"]) * float(al.at[j, "severity_value"]) * ups[j] for j in al.index}
    model = cp_model.CpModel()
    x = {(j, k): model.new_bool_var(f"x_{j}_{k}") for j in al.index for k in elig[j]}
    for j in al.index:
        vars_j = [x[j, k] for k in elig[j]]
        if bool(al.at[j, "mandatory_flag"]):
            model.add(sum(vars_j) == 1) if vars_j else model.add_bool_or([])  # infeasible if nobody eligible
        elif vars_j:
            model.add(sum(vars_j) <= 1)
    for k, H in cap.items():
        terms = [hours[j] * x[j, k] for j in al.index if (j, k) in x]
        if terms:
            model.add(sum(terms) <= int(round(H * 10)))
    model.maximize(sum(int(round(value[j] * SCALE)) * v for (j, _), v in x.items()))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = policy.time_limit_s
    solver.parameters.relative_gap_limit = policy.mip_gap
    solver.parameters.num_workers = 4
    solver.parameters.interleave_search = True  # deterministic multi-worker search (NFR-T-10)
    solver.parameters.random_seed = seed
    t0 = time.perf_counter()
    st = solver.solve(model)
    dt = time.perf_counter() - t0
    status = {cp_model.OPTIMAL: "optimal", cp_model.FEASIBLE: "feasible", cp_model.INFEASIBLE: "infeasible",
              cp_model.MODEL_INVALID: "error", cp_model.UNKNOWN: "error"}[st]
    solve = {"status": status, "solver": "or-tools cp-sat", "solve_time_s": round(dt, 4)}
    if status in ("optimal", "feasible"):
        obj, bound = solver.objective_value / SCALE, solver.best_objective_bound / SCALE
        solve |= {"objective": round(obj, 4), "mip_gap": round(abs(bound - obj) / max(1e-9, abs(obj)), 6)}
    res: dict[str, Any] = {"solve": solve, "capacity": mandatory_shortfall(alerts, analysts, elig)}
    if status not in ("optimal", "feasible"):
        res["escalation"] = {
            "reason": "Mandatory-review alerts exceed analyst capacity or lack an eligible analyst. "
                      "No mandatory alert has been dropped; add capacity or reassign.",
            **res["capacity"]}
        return res
    assign = {j: k for (j, k), v in x.items() if solver.value(v)}
    load = {k: 0.0 for k in cap}
    for j, k in assign.items():
        load[k] += float(al.at[j, "effort_hours"])
    rows = []
    for j in al.index:
        rows.append({"alert_id": j, "analyst_id": assign.get(j), "selected": j in assign,
                     "mandatory": bool(al.at[j, "mandatory_flag"]), "p_suspicious": float(al.at[j, "p_suspicious"]),
                     "expected_value": round(value[j], 4), "urgency": round(ups[j], 3),
                     "effort_hours": float(al.at[j, "effort_hours"]), "sla_hours_left": float(al.at[j, "sla_hours_left"]),
                     "scenario_code": al.at[j, "scenario_code"], "skill": al.at[j, "skill"],
                     "language": al.at[j, "language"],
                     "reason_codes": al.at[j, "reason_codes"] if "reason_codes" in al.columns else []})
    rows.sort(key=lambda r: (not r["mandatory"], -r["expected_value"]))
    escalate = [r for r in rows if not r["selected"] and r["sla_hours_left"] <= horizon_h]
    fifo = fifo_baseline(alerts, analysts, elig)
    sel_val = sum(value[j] for j in assign)
    res.update({
        "assignments": rows,
        "selected_count": len(assign),
        "selected_mandatory": sum(1 for j in assign if bool(al.at[j, "mandatory_flag"])),
        "expected_true_positives": round(sum(float(al.at[j, "p_suspicious"]) for j in assign), 3),
        "expected_value": round(sel_val, 4),
        "analyst_load": [{"analyst_id": k, "assigned_hours": round(v, 2), "capacity_hours": cap[k],
                          "utilisation": round(v / cap[k], 4)} for k, v in load.items()],
        "sla_escalations": [{"alert_id": r["alert_id"], "sla_hours_left": r["sla_hours_left"],
                             "mandatory": r["mandatory"]} for r in escalate],
        "fifo_baseline": fifo,
        "uplift_expected_true_positives_pct": round(100 * (sum(float(al.at[j, "p_suspicious"]) for j in assign)
                                                           / fifo["expected_true_positives"] - 1), 2)
        if fifo["expected_true_positives"] else None,
        "binding_constraints": [{"family": "analyst capacity", "analyst_id": k,
                                 "slack_hours": round(cap[k] - v, 2)} for k, v in load.items() if cap[k] - v < 0.5],
    })
    return res


def fifo_baseline(alerts: pd.DataFrame, analysts: pd.DataFrame, elig: dict[str, list[str]]) -> dict[str, Any]:
    """Status quo: oldest alerts first, first eligible analyst with room."""
    left = dict(zip(analysts.analyst_id, analysts.capacity_hours))
    tp = 0.0
    n = 0
    for a in alerts.sort_values("age_hours", ascending=False).itertuples():
        for k in elig[a.alert_id]:
            if left[k] >= a.effort_hours:
                left[k] -= a.effort_hours
                tp += a.p_suspicious
                n += 1
                break
    return {"selected_count": n, "expected_true_positives": round(tp, 3)}


def check_invariants(res: dict[str, Any], alerts: pd.DataFrame, analysts: pd.DataFrame) -> list[str]:
    """Invariant checker run on every M3 result (B11 "Invariant")."""
    errs = []
    if "assignments" not in res:
        return errs
    sel = {r["alert_id"]: r["analyst_id"] for r in res["assignments"] if r["selected"]}
    for j in alerts[alerts.mandatory_flag].alert_id:
        if j not in sel:
            errs.append(f"mandatory alert {j} dropped")
    cap = dict(zip(analysts.analyst_id, analysts.capacity_hours))
    eff = dict(zip(alerts.alert_id, alerts.effort_hours))
    load: dict[str, float] = {}
    for j, k in sel.items():
        load[k] = load.get(k, 0.0) + eff[j]
    for k, v in load.items():
        if v > cap[k] + 1e-6:
            errs.append(f"analyst {k} over capacity ({v} > {cap[k]})")
    return errs
