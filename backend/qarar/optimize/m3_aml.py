"""M3 AML Alert Triage Optimizer (B3.3): selection + assignment with OR-Tools CP-SAT.

max  sum_{j,k} p_j V_j u_j x_{j,k}
s.t. sum_k x_{j,k} <= 1                 for all j
     sum_k x_{j,k}  = 1                 for all j in M   (mandatory: sanctions, PEP, regulator typologies)
     sum_j h_j x_{j,k} <= H_k           for all k        (analyst capacity)
     x_{j,k} <= e_{j,k}                                  (skill, language, conflict of interest)

If mandatory alerts alone cannot fit, the model is infeasible *by design*: QARAR reports the shortfall
in analyst hours and escalates, and never drops a mandatory alert (BR-AML-03).

Linked alerts (BR-AML-06) are grouped into **cases** before optimisation: alerts on the same customer, or on
customers connected in the transaction network, are investigated together by one analyst. A case is
mandatory if any member is; its effort is the members' effort times an efficiency factor (shared review);
an analyst may take it only with every skill and language it needs and no conflict with any customer in it.
The formulation above then applies with j ranging over cases.
"""

from __future__ import annotations

import math
import zlib
import time
from typing import Any

import networkx as nx
import pandas as pd
from ortools.sat.python import cp_model

from ..core.config import get_settings
from .common import SolverPolicy

SCALE = 1000  # CP-SAT needs integer coefficients


def urgency(sla_hours_left: float, horizon_h: float = 24.0) -> float:
    """u_j rises as the SLA nears: 1 when far away, up to 3 when due inside the planning horizon."""
    return 1.0 + 2.0 * math.exp(-max(sla_hours_left, 0.0) / horizon_h)


def build_cases(alerts: pd.DataFrame, links: pd.DataFrame | None = None, max_case_size: int = 8,
                max_case_hours: float | None = None, efficiency: float = 0.85) -> dict[str, list[str]]:
    """Connected components over alerts joined by shared customer or a transaction link between customers.

    Components are split so no case exceeds ``max_case_size`` alerts or ``max_case_hours`` of effort (the
    largest analyst's capacity), so every case stays workable by one analyst in the period.
    """
    eff = dict(zip(alerts.alert_id, alerts.effort_hours))
    g = nx.Graph()
    g.add_nodes_from(alerts.alert_id)
    by_cust = alerts.groupby("customer_id")["alert_id"].apply(list).to_dict()
    for ids in by_cust.values():
        for a, b in zip(ids, ids[1:]):
            g.add_edge(a, b)
    if links is not None and len(links):
        for ca, cb in zip(links.customer_a, links.customer_b):
            if ca in by_cust and cb in by_cust:
                g.add_edge(by_cust[ca][0], by_cust[cb][0])
    cases: dict[str, list[str]] = {}

    def emit(part: list[str]) -> None:
        cases[f"CASE-{part[0]}" if len(part) > 1 else part[0]] = part

    for comp in sorted((sorted(c) for c in nx.connected_components(g)), key=lambda c: c[0]):
        part: list[str] = []
        for j in comp:
            trial = part + [j]
            hours = sum(float(eff[x]) for x in trial) * (efficiency if len(trial) > 1 else 1.0)
            if part and (len(trial) > max_case_size or (max_case_hours is not None and hours > max_case_hours)):
                emit(part)
                part = [j]
            else:
                part = trial
        if part:
            emit(part)
    return cases


def eligibility(alerts: pd.DataFrame, analysts: pd.DataFrame, cases: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Analysts who may take each case: every skill and language it needs, no conflict with any of its customers.

    Computed once per distinct (skills, languages) requirement and then filtered through a customer -> conflicted
    analysts index, so 100,000 alerts x 300 analysts takes seconds rather than minutes.
    """
    skill = dict(zip(alerts.alert_id, alerts.skill))
    lang = dict(zip(alerts.alert_id, alerts.language))
    cust = dict(zip(alerts.alert_id, alerts.customer_id))
    team = [(k.analyst_id, frozenset(k.skills), frozenset(k.languages)) for k in analysts.itertuples()]
    conflicted: dict[str, set[str]] = {}
    for k in analysts.itertuples():
        for c in k.conflicts:
            conflicted.setdefault(c, set()).add(k.analyst_id)
    cases = cases or {j: [j] for j in alerts.alert_id}
    memo: dict[tuple[frozenset, frozenset], list[str]] = {}
    elig: dict[str, list[str]] = {}
    for cid, members in cases.items():
        key = (frozenset(skill[j] for j in members), frozenset(lang[j] for j in members))
        base = memo.get(key)
        if base is None:
            base = memo[key] = [a for a, sk, lg in team if key[0] <= sk and key[1] <= lg]
        blocked = set().union(*(conflicted.get(cust[j], set()) for j in members)) if conflicted else set()
        elig[cid] = [a for a in base if a not in blocked] if blocked else list(base)
    return elig


def mandatory_shortfall(alerts: pd.DataFrame, analysts: pd.DataFrame, elig: dict[str, list[str]],
                        cases: dict[str, list[str]] | None = None) -> dict[str, Any]:
    mand = alerts[alerts.mandatory_flag]
    need = float(mand.effort_hours.sum())
    have = float(analysts.capacity_hours.sum())
    cases = cases or {j: [j] for j in alerts.alert_id}
    mand_ids = set(mand.alert_id)
    no_one = [cid for cid, m in cases.items() if mand_ids & set(m) and not elig[cid]]
    return {"mandatory_alerts": int(len(mand)), "mandatory_hours": round(need, 2), "capacity_hours": round(have, 2),
            "shortfall_hours": round(max(0.0, need - have), 2), "mandatory_without_eligible_analyst": no_one}


def triage(alerts: pd.DataFrame, analysts: pd.DataFrame, *, horizon_h: float = 24.0, links: pd.DataFrame | None = None,
           case_efficiency: float = 0.85, policy: SolverPolicy | None = None, seed: int = 0,
           split_mandatory_cases: bool = False, candidate_factor: float = 3.0,
           max_analysts_per_case: int = 24, warm_start: bool | None = None, target_variables: int = 100_000) -> dict[str, Any]:
    """Select and assign alerts (as linked cases). Mandatory coverage is a hard rule and grouping a convenience:
    if grouping makes the plan infeasible, cases holding a mandatory alert are split and the model is re-solved."""
    policy = policy or SolverPolicy()
    al = alerts.set_index("alert_id")
    cap = dict(zip(analysts.analyst_id, analysts.capacity_hours))
    # Fast escalation: if mandatory work exceeds every analyst-hour even at the best case-grouping efficiency, no
    # assignment can exist, so report the shortfall without spending solver time on proving it.
    mand_hours = float(alerts.loc[alerts.mandatory_flag.astype(bool), "effort_hours"].sum())
    if mand_hours * min(1.0, case_efficiency) > float(sum(cap.values())) + 1e-9:
        elig0 = eligibility(alerts[alerts.mandatory_flag.astype(bool)], analysts)
        shortfall = mandatory_shortfall(alerts, analysts, elig0)
        return {"solve": {"status": "infeasible", "solver": "capacity pre-check", "solve_time_s": 0.0},
                "capacity": shortfall, "escalation": {
                    "reason": "Mandatory-review alerts exceed analyst capacity. No mandatory alert has been dropped; add capacity.",
                    **shortfall}}
    cases = build_cases(alerts, links, max_case_hours=max(cap.values()), efficiency=case_efficiency)
    mand_ids = set(alerts.loc[alerts.mandatory_flag.astype(bool), "alert_id"])
    relaxed: list[str] = []
    if split_mandatory_cases:
        for cid in [c for c, m in cases.items() if len(m) > 1 and mand_ids & set(m)]:
            relaxed.append(cid)
            for j in cases.pop(cid):
                cases[j] = [j]
    elig = eligibility(alerts, analysts, cases)
    # A linked case that no single analyst can take (skills, languages, conflicts) is worked alert by alert, so
    # grouping can never make an alert, least of all a mandatory one, unworkable.
    for cid in [c for c, m in cases.items() if len(m) > 1 and not elig[c]]:
        members = cases.pop(cid)
        single = {j: [j] for j in members}
        cases.update(single)
        elig.pop(cid)
        elig.update(eligibility(alerts[alerts.alert_id.isin(members)], analysts, single))
    ups = {j: urgency(float(al.at[j, "sla_hours_left"]), horizon_h) for j in al.index}
    value = {j: float(al.at[j, "p_suspicious"]) * float(al.at[j, "severity_value"]) * ups[j] for j in al.index}
    c_effort = {c: sum(float(al.at[j, "effort_hours"]) for j in m) * (case_efficiency if len(m) > 1 else 1.0)
                for c, m in cases.items()}
    # tenths of an hour, rounded *up* so the solver never under-counts an analyst's true load
    c_hours = {c: math.ceil(e * 10 - 1e-9) for c, e in c_effort.items()}
    c_value = {c: sum(value[j] for j in m) for c, m in cases.items()}
    c_mand = {c: any(bool(al.at[j, "mandatory_flag"]) for j in m) for c, m in cases.items()}
    # Candidate pruning (large backlogs): keep every mandatory case, plus the optional cases with the best value per
    # hour until they cover `candidate_factor` x the analysts' total hours. Analysts can work only a fraction of a big
    # backlog, and cases far below that density cannot compete for the hours; the count pruned is reported.
    total_cap = float(sum(cap.values()))
    optional = sorted((c for c in cases if not c_mand[c]), key=lambda c: -c_value[c] / max(c_effort[c], 1e-9))
    keep, acc = set(c for c in cases if c_mand[c]), sum(c_effort[c] for c in cases if c_mand[c])
    for c in optional:
        if acc > candidate_factor * total_cap:
            break
        keep.add(c)
        acc += c_effort[c]
    pruned = len(cases) - len(keep)
    # Large teams: analysts with the same skills are interchangeable, so each case keeps a deterministic, evenly spread
    # subset of its eligible analysts. This bounds the model at cases x max_analysts_per_case variables.
    # The cap also adapts so the model stays near ``target_variables`` (memory grows with model size; a 230k-variable
    # model exhausted a 15 GB host), but never below 6 analysts per case.
    cap_k = max_analysts_per_case
    n_vars = sum(len(elig[c]) for c in keep)
    if n_vars > target_variables:
        cap_k = max(6, min(max_analysts_per_case, int(target_variables / max(1, len(keep)))))
    trimmed = 0
    for c in keep:
        if len(elig[c]) > cap_k:
            elig[c] = sorted(elig[c], key=lambda k, c=c: zlib.crc32(f"{c}|{k}".encode()))[:cap_k]
            trimmed += 1
    model = cp_model.CpModel()
    x = {(c, k): model.new_bool_var(f"x_{c}_{k}") for c in cases if c in keep for k in elig[c]}
    for c in (c for c in cases if c in keep):
        vars_c = [x[c, k] for k in elig[c]]
        if c_mand[c]:
            model.add(sum(vars_c) == 1) if vars_c else model.add_bool_or([])  # infeasible if nobody eligible
        elif vars_c:
            model.add(sum(vars_c) <= 1)
    for k, H in cap.items():
        terms = [c_hours[c] * x[c, k] for c in cases if (c, k) in x]
        if terms:
            model.add(sum(terms) <= int(round(H * 10)))
    model.maximize(sum(int(round(c_value[c] * SCALE)) * v for (c, _), v in x.items()))
    # Warm start: a greedy plan (mandatory cases first, most constrained first; then optional cases by value per hour,
    # each to the eligible analyst with the most hours left) gives CP-SAT a feasible point immediately on large backlogs.
    left = {k: int(round(H * 10)) for k, H in cap.items()}
    hint: dict[str, str] = {}
    order = sorted((c for c in cases if c in keep and c_mand[c]), key=lambda c: (len(elig[c]), -c_hours[c]))
    order += sorted((c for c in cases if c in keep and not c_mand[c]), key=lambda c: -c_value[c] / max(c_effort[c], 1e-9))
    for c in order:
        best = max((k for k in elig[c] if left[k] >= c_hours[c]), key=lambda k: left[k], default=None)
        if best is not None:
            hint[c] = best
            left[best] -= c_hours[c]
    # Measured: on mid-size models the hint slows CP-SAT down (about 2x at 27k variables), so by default it is used only
    # on very large models, where finding a first feasible plan is the bottleneck.
    use_hint = warm_start if warm_start is not None else len(x) > 50_000
    if use_hint:
        for (c, k), v in x.items():
            model.add_hint(v, 1 if hint.get(c) == k else 0)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = policy.remaining()
    solver.parameters.max_memory_in_mb = get_settings().solver_max_memory_mb
    solver.parameters.relative_gap_limit = policy.mip_gap
    solver.parameters.num_workers = 4 if len(x) <= 300_000 else 2  # each worker holds a model copy
    solver.parameters.interleave_search = True  # deterministic multi-worker search (NFR-T-10)
    solver.parameters.random_seed = seed
    t0 = time.perf_counter()
    st = solver.solve(model)
    dt = time.perf_counter() - t0
    # UNKNOWN means the time ran out before any plan was found: that is not proof that none exists.
    status = {cp_model.OPTIMAL: "optimal", cp_model.FEASIBLE: "feasible", cp_model.INFEASIBLE: "infeasible",
              cp_model.MODEL_INVALID: "error", cp_model.UNKNOWN: "timed_out"}[st]
    solve = {"status": status, "solver": "or-tools cp-sat", "solve_time_s": round(dt, 4),
             "warm_start": use_hint, "greedy_hint_cases": len(hint) if use_hint else 0}
    if status in ("optimal", "feasible"):
        obj, bound = solver.objective_value / SCALE, solver.best_objective_bound / SCALE
        solve |= {"objective": round(obj, 4), "mip_gap": round(abs(bound - obj) / max(1e-9, abs(obj)), 6)}
    res: dict[str, Any] = {"solve": solve, "capacity": mandatory_shortfall(alerts, analysts, elig, cases)}
    solve["candidates"], solve["pruned_cases"], solve["variables"], solve["analyst_sets_trimmed"] = len(keep), pruned, len(x), trimmed
    solve["analysts_per_case_cap"] = cap_k
    if status == "infeasible" and not split_mandatory_cases and any(len(m) > 1 and mand_ids & set(m) for m in cases.values()):
        remaining = SolverPolicy(max(5.0, policy.time_limit_s - dt), policy.mip_gap, policy.solver, deadline=policy.deadline)
        retry = triage(alerts, analysts, horizon_h=horizon_h, links=links, case_efficiency=case_efficiency, policy=remaining,
                       seed=seed, split_mandatory_cases=True, candidate_factor=candidate_factor,
                       max_analysts_per_case=max_analysts_per_case, warm_start=warm_start, target_variables=target_variables)
        retry["solve"]["first_attempt"] = solve
        return retry
    res["grouping_relaxed_for_mandatory"] = relaxed
    if status == "timed_out":
        res["escalation"] = {"reason": "No plan was found within the time limit. This is not proof that none exists: "
                                       "run in batch mode or reduce the backlog. No mandatory alert has been dropped.",
                             "timed_out": True, **res["capacity"]}
        return res
    if status not in ("optimal", "feasible"):
        res["escalation"] = {
            "reason": "Mandatory-review alerts exceed analyst capacity or lack an eligible analyst. "
                      "No mandatory alert has been dropped; add capacity or reassign.",
            **res["capacity"]}
        return res
    case_of = {j: c for c, m in cases.items() for j in m}
    c_assign = {c: k for (c, k), v in x.items() if solver.value(v)}
    assign = {j: c_assign[case_of[j]] for j in al.index if case_of[j] in c_assign}
    load = {k: 0.0 for k in cap}
    for c, k in c_assign.items():
        load[k] += c_effort[c]
    rows = []
    for j in al.index:
        c = case_of[j]
        rows.append({"alert_id": j, "case_id": c, "case_size": len(cases[c]), "analyst_id": assign.get(j),
                     "selected": j in assign, "mandatory": bool(al.at[j, "mandatory_flag"]),
                     "p_suspicious": float(al.at[j, "p_suspicious"]), "expected_value": round(value[j], 4),
                     "urgency": round(ups[j], 3), "effort_hours": float(al.at[j, "effort_hours"]),
                     "sla_hours_left": float(al.at[j, "sla_hours_left"]), "scenario_code": al.at[j, "scenario_code"],
                     "skill": al.at[j, "skill"], "language": al.at[j, "language"], "customer_id": al.at[j, "customer_id"],
                     "reason_codes": al.at[j, "reason_codes"] if "reason_codes" in al.columns else []})
    rows.sort(key=lambda r: (not r["mandatory"], -r["expected_value"]))
    escalate = [r for r in rows if not r["selected"] and r["sla_hours_left"] <= horizon_h]
    fifo = fifo_baseline(alerts, analysts, eligibility(alerts, analysts))
    multi = {c: m for c, m in cases.items() if len(m) > 1}
    res.update({
        "assignments": rows,
        "cases": [{"case_id": c, "alerts": m, "analyst_id": c_assign.get(c), "effort_hours": round(c_effort[c], 2),
                   "expected_value": round(c_value[c], 4), "mandatory": c_mand[c],
                   "customers": sorted({al.at[j, "customer_id"] for j in m})} for c, m in multi.items()],
        "case_count": len(cases), "linked_cases": len(multi), "linked_alerts": sum(len(m) for m in multi.values()),
        "selected_count": len(assign),
        "selected_mandatory": sum(1 for j in assign if bool(al.at[j, "mandatory_flag"])),
        "expected_true_positives": round(sum(float(al.at[j, "p_suspicious"]) for j in assign), 3),
        "expected_value": round(sum(value[j] for j in assign), 4),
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
    picked: list[str] = []
    for a in alerts.sort_values("age_hours", ascending=False).itertuples():
        for k in elig[a.alert_id]:
            if left[k] >= a.effort_hours:
                left[k] -= a.effort_hours
                tp += a.p_suspicious
                picked.append(a.alert_id)
                break
    return {"selected_count": len(picked), "expected_true_positives": round(tp, 3), "selected_ids": picked}


def check_invariants(res: dict[str, Any], alerts: pd.DataFrame, analysts: pd.DataFrame) -> list[str]:
    """Invariant checker run on every M3 result (B11 "Invariant")."""
    errs = []
    if "assignments" not in res:
        return errs
    sel = {r["alert_id"]: r["analyst_id"] for r in res["assignments"] if r["selected"]}
    for j in alerts[alerts.mandatory_flag].alert_id:
        if j not in sel:
            errs.append(f"mandatory alert {j} dropped")
    by_case: dict[str, set] = {}
    for r in res["assignments"]:
        by_case.setdefault(r.get("case_id", r["alert_id"]), set()).add(r["analyst_id"])
    for c, owners in by_case.items():
        if len(owners) > 1:
            errs.append(f"case {c} split across analysts or partly dropped")
    # recompute each analyst's load independently of the solver's own summary
    cap = dict(zip(analysts.analyst_id, analysts.capacity_hours))
    eff = dict(zip(alerts.alert_id, alerts.effort_hours))
    linked = {c["case_id"]: c for c in res.get("cases", [])}
    load: dict[str, float] = {}
    for r in res["assignments"]:
        if r["selected"] and r.get("case_id", r["alert_id"]) not in linked:
            load[r["analyst_id"]] = load.get(r["analyst_id"], 0.0) + float(eff[r["alert_id"]])
    for c in linked.values():
        if c["analyst_id"]:
            load[c["analyst_id"]] = load.get(c["analyst_id"], 0.0) + float(c["effort_hours"])
    for k, v in load.items():
        if v > cap[k] + 1e-6:
            errs.append(f"analyst {k} over capacity ({v:.2f} > {cap[k]})")
    return errs
