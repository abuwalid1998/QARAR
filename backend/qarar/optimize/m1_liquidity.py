"""M1 Liquidity & Payment Resilience formulations (B3.1).

(a) minimum intraday buffer from Monte Carlo NCP paths          -> BR-LPR-02
(b) payment release scheduling MILP (min peak usage + delay)    -> BR-LPR-03
(c) provider-outage rerouting LP (min-cost flow, with duals)    -> BR-LPR-04/05
plus BCBS 248 intraday monitoring indicators                    -> BR-LPR-06
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import pyomo.environ as pyo

from ..data.synthetic import PRIORITY_WEIGHT
from .common import SolverPolicy, binding_constraints, solve_pyomo


# ------------------------------------------------------------------------------------------------ (a)
def minimum_buffer(ncp_paths: np.ndarray, alpha: float) -> dict[str, Any]:
    """B* = min{B : (1/S) sum_s 1[L_s > B] <= alpha}, with L_s = max_t(-NCP_{s,t}) (floored at 0)."""
    L = np.maximum(np.max(-ncp_paths, axis=1), 0.0)
    S = len(L)
    Ls = np.sort(L)
    k = int(np.floor(alpha * S))  # number of paths allowed to exceed B
    b_star = float(Ls[S - k - 1]) if S - k - 1 >= 0 else 0.0
    return {
        "buffer": round(b_star, 4),
        "alpha": alpha,
        "paths": S,
        "breach_probability": float((L > b_star).mean()),
        "peak_need_percentiles": {p: round(float(np.percentile(L, q)), 4)
                                  for p, q in (("P50", 50), ("P90", 90), ("P95", 95), ("P99", 99), ("P99.9", 99.9))},
        "histogram": _hist(L),
    }


def _hist(x: np.ndarray, bins: int = 30) -> dict[str, list[float]]:
    counts, edges = np.histogram(x, bins=bins)
    return {"edges": np.round(edges, 3).tolist(), "counts": counts.astype(int).tolist()}


def bcbs248_indicators(ncp_p50: np.ndarray, buffer: float, outflow_p50: np.ndarray, inflow_p50: np.ndarray,
                       critical_outflow: float) -> dict[str, Any]:
    """BCBS 248 monitoring tools A(i)-A(iii), B(i), C(i) computed from the same forecast."""
    largest_net_negative = float(max(0.0, -ncp_p50.min()))
    largest_net_positive = float(max(0.0, ncp_p50.max()))
    cum_out = np.cumsum(outflow_p50)
    cum_in = np.cumsum(inflow_p50)
    def time_to(frac: float, cum: np.ndarray) -> int:
        return int(np.searchsorted(cum, frac * cum[-1]))
    return {
        "A1_daily_max_intraday_liquidity_usage": {"largest_net_negative": round(largest_net_negative, 4),
                                                  "largest_net_positive": round(largest_net_positive, 4)},
        "A2_available_intraday_liquidity_start_of_day": round(buffer, 4),
        "A3_total_payments": {"sent": round(float(outflow_p50.sum()), 4), "received": round(float(inflow_p50.sum()), 4)},
        "A4_time_specific_obligations": round(critical_outflow, 4),
        "B_intraday_throughput": {
            "outflow_bucket_25_50_75pct": [time_to(f, cum_out) for f in (0.25, 0.5, 0.75)],
            "inflow_bucket_25_50_75pct": [time_to(f, cum_in) for f in (0.25, 0.5, 0.75)],
        },
        "C1_usage_vs_available": round(largest_net_negative / buffer, 4) if buffer > 0 else None,
    }


# ------------------------------------------------------------------------------------------------ (b)
def schedule_payments(payments: pd.DataFrame, inflow: np.ndarray, *, base_outflow: np.ndarray | None = None,
                      opening_balance: float = 0.0, intraday_credit: float = 1e9, gamma: float = 0.01,
                      policy: SolverPolicy | None = None) -> dict[str, Any]:
    """min U + gamma * sum c_pt x_pt  s.t. each payment released once in [e_p, d_p], cumulative usage <= U,
    U <= B0 + C_intraday.  Inflows reduce usage; ``base_outflow`` is unschedulable traffic."""
    policy = policy or SolverPolicy()
    T = len(inflow)
    base = np.zeros(T) if base_outflow is None else base_outflow
    P = list(payments.payment_id)
    pr = payments.set_index("payment_id")
    win = {p: range(int(pr.at[p, "earliest"]), int(pr.at[p, "deadline"]) + 1) for p in P}
    pairs = [(p, t) for p in P for t in win[p]]
    urgency = {"critical": 10.0, "high": 3.0, "normal": 1.0, "low": 0.5}
    m = pyo.ConcreteModel("m1_release_schedule")
    m.PT = pyo.Set(initialize=pairs, dimen=2)
    m.x = pyo.Var(m.PT, within=pyo.Binary)
    m.U = pyo.Var(within=pyo.NonNegativeReals)
    cost = {(p, t): (t - win[p].start) * urgency[pr.at[p, "priority"]] * float(pr.at[p, "value"]) for p, t in pairs}
    m.obj = pyo.Objective(expr=m.U + gamma * sum(cost[i] * m.x[i] for i in pairs), sense=pyo.minimize)
    m.once = pyo.Constraint(P, rule=lambda m, p: sum(m.x[p, t] for t in win[p]) == 1)
    by_t: dict[int, list[str]] = {t: [] for t in range(T)}
    for p, t in pairs:
        by_t[t].append(p)
    # cumulative net usage, linear in size: cum_t = cum_{t-1} + releases_t + base_t - inflow_t
    m.cum = pyo.Var(range(T), within=pyo.Reals)
    def cum_rule(m, t):
        prev = m.cum[t - 1] if t > 0 else -opening_balance
        rel = sum(float(pr.at[p, "value"]) * m.x[p, t] for p in by_t[t])
        return m.cum[t] == prev + rel + float(base[t]) - float(inflow[t])
    m.cum_def = pyo.Constraint(range(T), rule=cum_rule)
    m.peak = pyo.Constraint(range(T), rule=lambda m, t: m.cum[t] <= m.U)
    m.limit = pyo.Constraint(expr=m.U <= intraday_credit)
    sol = solve_pyomo(m, policy)
    result: dict[str, Any] = {"solve": sol.to_dict()}
    # FIFO baseline: everything released at its earliest bucket
    fifo_out = np.zeros(T)
    for p in P:
        fifo_out[int(pr.at[p, "earliest"])] += float(pr.at[p, "value"])
    fifo_peak = float(max(0.0, np.max(np.cumsum(fifo_out + base - inflow) - opening_balance)))
    result["baseline_peak_usage_fifo"] = round(fifo_peak, 4)
    if not sol.ok:
        result["explanation"] = ("No release schedule keeps usage within opening balance + intraday credit; "
                                 "raise the credit line or relax deadlines.")
        return result
    release = {p: next(t for t in win[p] if pyo.value(m.x[p, t]) > 0.5) for p in P}
    sched_out = np.zeros(T)
    for p, t in release.items():
        sched_out[t] += float(pr.at[p, "value"])
    cum = np.cumsum(sched_out + base - inflow) - opening_balance
    U = float(pyo.value(m.U))
    result.update({
        "peak_usage": round(U, 4),
        "peak_reduction_vs_fifo": round(fifo_peak - U, 4),
        "peak_reduction_pct": round(100 * (fifo_peak - U) / fifo_peak, 2) if fifo_peak > 0 else 0.0,
        "schedule": [{"payment_id": p, "release_bucket": release[p], "earliest": win[p].start,
                      "deadline": win[p].stop - 1, "value": float(pr.at[p, "value"]),
                      "priority": pr.at[p, "priority"], "delayed_buckets": release[p] - win[p].start} for p in P],
        "cumulative_usage": np.round(cum, 4).tolist(),
        "fifo_cumulative_usage": np.round(np.cumsum(fifo_out + base - inflow) - opening_balance, 4).tolist(),
        "peak_buckets": [int(t) for t in np.where(np.abs(cum - U) < 1e-6 * max(1, U))[0]],
        "credit_limit_binding": abs(U - intraday_credit) < 1e-6 * max(1.0, intraday_credit),
    })
    return result


# ------------------------------------------------------------------------------------------------ (c)
@dataclass
class RerouteInputs:
    segments: pd.DataFrame        # segment, institution_id, payment_type, priority, t, volume, avg_value_musd
    channels: pd.DataFrame        # channel_id, type, capacity_per_hour, eligible_types
    outage: dict[str, set[int]]   # channel_id -> hours down
    lam: float = 0.2              # weight of operational cost
    allow_extra_capacity: bool = True
    critical_unrouted_zero: bool = True
    extra_capacity_unit_cost: float = 20.0
    capacity_haircut: float = 1.0  # scenario multiplier on surviving capacity


NATIVE = {"rtgs_large": "RTGS", "ach_bulk": "ACH", "instant_p2p": "instant", "card_pos": "card", "wallet_p2m": "wallet"}


def _kappa(ptype: str, ch: pd.Series) -> float:
    if ch["type"] == NATIVE[ptype] and "contingency" not in str(ch.get("operator", "")) \
            and "backup" not in str(ch.get("operator", "")):
        return 0.0
    return 1.0 if ch["type"] == NATIVE[ptype] else 2.0


def baseline_shares(inp: RerouteInputs) -> dict[tuple[str, str], float]:
    """How each payment type is split across its *native* channels in normal operation (capacity-weighted)."""
    shares: dict[tuple[str, str], float] = {}
    ch = inp.channels
    for ptype in NATIVE:
        native = ch[(ch.type == NATIVE[ptype]) & ch.eligible_types.map(lambda e, p=ptype: p in e)]
        if native.empty:
            continue
        native = native[[_kappa(ptype, r) == 0.0 for _, r in native.iterrows()]]
        tot = native.capacity_per_hour.sum()
        for _, r in native.iterrows():
            shares[(ptype, r.channel_id)] = float(r.capacity_per_hour / tot) if tot else 0.0
    return shares


def reroute(inp: RerouteInputs, policy: SolverPolicy | None = None) -> dict[str, Any]:
    policy = policy or SolverPolicy()
    seg = inp.segments
    T = [int(t) for t in sorted(seg.t.unique())]
    K = sorted(seg.segment.unique())
    info = seg.drop_duplicates("segment").set_index("segment")
    D = {(r.segment, int(r.t)): float(r.volume) for r in seg.itertuples()}
    ch = inp.channels.set_index("channel_id")
    C = list(ch.index)
    elig = [(k, c) for k in K for c in C if info.at[k, "payment_type"] in ch.at[c, "eligible_types"]]
    kappa = {(k, c): _kappa(info.at[k, "payment_type"], ch.loc[c]) for k, c in elig}
    w = {k: PRIORITY_WEIGHT[info.at[k, "priority"]] for k in K}
    o = {(c, t): 1.0 if t in inp.outage.get(c, set()) else 0.0 for c in C for t in T}
    cap = {(c, t): float(ch.at[c, "capacity_per_hour"]) * (inp.capacity_haircut if o[c, t] == 0 else 1.0)
           for c in C for t in T}

    m = pyo.ConcreteModel("m1_outage_reroute")
    m.KCT = pyo.Set(initialize=[(k, c, t) for k, c in elig for t in T], dimen=3)
    m.y = pyo.Var(m.KCT, within=pyo.NonNegativeReals)
    m.u = pyo.Var(K, T, within=pyo.NonNegativeReals)
    m.delta = pyo.Var(C, within=pyo.NonNegativeReals)
    for c in C:  # extra capacity can only be bought on channels that are up at some point
        if not inp.allow_extra_capacity or all(o[c, t] for t in T):
            m.delta[c].fix(0.0)
    m.obj = pyo.Objective(
        expr=sum(w[k] * m.u[k, t] for k in K for t in T)
        + inp.lam * sum(kappa[k, c] * m.y[k, c, t] for k, c, t in m.KCT)
        + sum(inp.extra_capacity_unit_cost * m.delta[c] for c in C), sense=pyo.minimize)
    by_k: dict[str, list[str]] = {k: [] for k in K}
    by_c: dict[str, list[str]] = {c: [] for c in C}
    for k, c in elig:
        by_k[k].append(c)
        by_c[c].append(k)
    m.demand = pyo.Constraint(K, T, rule=lambda m, k, t: sum(m.y[k, c, t] for c in by_k[k]) + m.u[k, t] == D.get((k, t), 0.0))
    m.capacity = pyo.Constraint(
        C, T, rule=lambda m, c, t: (sum(m.y[k, c, t] for k in by_c[c]) <= (1 - o[c, t]) * cap[c, t] + m.delta[c])
        if by_c[c] else pyo.Constraint.Skip)
    crit = [k for k in K if info.at[k, "priority"] == "critical"]
    if inp.critical_unrouted_zero:
        for k in crit:
            for t in T:
                m.u[k, t].fix(0.0)
    sol = solve_pyomo(m, policy, duals=True)
    res: dict[str, Any] = {"solve": sol.to_dict()}
    shares = baseline_shares(inp)
    # disrupted volume: what outaged channels would have carried in normal operation
    disrupted_vol = disrupted_val = 0.0
    affected: dict[str, float] = {}
    for r in seg.itertuples():
        for c in C:
            if o[c, int(r.t)] and (r.payment_type, c) in shares:
                v = r.volume * shares[(r.payment_type, c)]
                disrupted_vol += v
                disrupted_val += v * r.avg_value_musd
                affected[r.institution_id] = affected.get(r.institution_id, 0.0) + v * r.avg_value_musd
    res["disrupted"] = {"volume": round(disrupted_vol, 1), "value_musd": round(disrupted_val, 3),
                        "affected_institutions": [{"institution_id": i, "value_musd": round(v, 3)}
                                                  for i, v in sorted(affected.items(), key=lambda x: -x[1])]}
    if not sol.ok:
        res["explanation"] = ("Critical-priority volume cannot be routed with surviving capacity and extra capacity "
                              "is not allowed. Allow extra capacity or relax the critical-priority constraint.")
        return res
    y = {(k, c, t): pyo.value(m.y[k, c, t]) for k, c, t in m.KCT}
    u = {(k, t): pyo.value(m.u[k, t]) for k in K for t in T}
    total = sum(D.values())
    unrouted_by_pri: dict[str, dict[str, float]] = {}
    for (k, t), v in u.items():
        pri = info.at[k, "priority"]
        d = unrouted_by_pri.setdefault(pri, {"volume": 0.0, "value_musd": 0.0})
        d["volume"] += v
        d["value_musd"] += v * float(info.at[k, "avg_value_musd"])
    load = {c: [sum(y[k, c, t] for k in by_c[c]) for t in T] for c in C}
    cap_duals = {}
    for c in C:
        ds = [abs(m.dual.get(m.capacity[c, t], 0.0) or 0.0) for t in T if (c, t) in m.capacity]
        cap_duals[c] = {"sum": round(sum(ds), 4), "max_hourly": round(max(ds) if ds else 0.0, 4),
                        "binding_hours": int(sum(1 for d in ds if d > 1e-9))}
    plan_rows = []
    for c in C:
        per_type: dict[str, float] = {}
        for k in by_c[c]:
            per_type[info.at[k, "payment_type"]] = per_type.get(info.at[k, "payment_type"], 0.0) + sum(y[k, c, t] for t in T)
        plan_rows.append({"channel_id": c, "volume": round(sum(load[c]), 1), "by_payment_type":
                          {a: round(b, 1) for a, b in per_type.items() if b > 1e-6},
                          "extra_capacity": round(pyo.value(m.delta[c]), 2),
                          "marginal_value_of_capacity": cap_duals[c], "outage_hours": len(inp.outage.get(c, set()))})
    unrouted_total = sum(u.values())
    res.update({
        "objective_breakdown": {
            "weighted_unrouted": round(sum(w[k] * u[k, t] for k in K for t in T), 3),
            "operational_cost": round(inp.lam * sum(kappa[k, c] * v for (k, c, _), v in y.items()), 3),
            "extra_capacity_cost": round(sum(inp.extra_capacity_unit_cost * pyo.value(m.delta[c]) for c in C), 3)},
        "total_volume": round(total, 1),
        "routed_share": round(1 - unrouted_total / total, 6) if total else 1.0,
        "unrouted": {"volume": round(unrouted_total, 1), "by_priority": {p: {a: round(b, 3) for a, b in d.items()}
                                                                         for p, d in unrouted_by_pri.items()}},
        "priority_volume_routable_share": _priority_share(seg, u, info),
        "plan": plan_rows,
        "channel_load": {c: np.round(load[c], 1).tolist() for c in C},
        "channel_capacity": {c: [round((1 - o[c, t]) * cap[c, t] + pyo.value(m.delta[c]), 1) for t in T] for c in C},
        "binding_constraints": binding_constraints(m, limit=25, labels={"capacity": "channel capacity",
                                                                       "demand": "segment demand balance"}),
        "_load_by_type": _load_by_type(y, info, C, T),
        "_unrouted_by_type": _unrouted_by_type(u, info, T),
    })
    return res


def _priority_share(seg: pd.DataFrame, u: dict, info: pd.DataFrame) -> float:
    pri = seg[seg.priority.isin(["critical", "high"])]
    tot = pri.volume.sum()
    un = sum(v for (k, _), v in u.items() if info.at[k, "priority"] in ("critical", "high"))
    return round(float(1 - un / tot), 6) if tot else 1.0


def _load_by_type(y: dict, info: pd.DataFrame, C: list[str], T: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for (k, c, t), v in y.items():
        pt = info.at[k, "payment_type"]
        out.setdefault(c, {}).setdefault(pt, np.zeros(len(T)))[T.index(t)] += v
    return out


def _unrouted_by_type(u: dict, info: pd.DataFrame, T: list[int]) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for (k, t), v in u.items():
        pt = info.at[k, "payment_type"]
        out.setdefault(pt, np.zeros(len(T)))[T.index(t)] += v
    return out


def minimum_extra_capacity(inp: RerouteInputs, policy: SolverPolicy | None = None) -> dict[str, Any]:
    """BR-LPR-05: smallest total extra capacity so that nothing is left unrouted."""
    policy = policy or SolverPolicy()
    seg = inp.segments
    T = [int(t) for t in sorted(seg.t.unique())]
    K = sorted(seg.segment.unique())
    info = seg.drop_duplicates("segment").set_index("segment")
    D = {(r.segment, int(r.t)): float(r.volume) for r in seg.itertuples()}
    ch = inp.channels.set_index("channel_id")
    C = list(ch.index)
    elig = [(k, c) for k in K for c in C if info.at[k, "payment_type"] in ch.at[c, "eligible_types"]]
    o = {(c, t): 1.0 if t in inp.outage.get(c, set()) else 0.0 for c in C for t in T}
    m = pyo.ConcreteModel("m1_min_extra_capacity")
    m.KCT = pyo.Set(initialize=[(k, c, t) for k, c in elig for t in T], dimen=3)
    m.y = pyo.Var(m.KCT, within=pyo.NonNegativeReals)
    m.delta = pyo.Var(C, within=pyo.NonNegativeReals)
    for c in C:
        if all(o[c, t] for t in T):
            m.delta[c].fix(0.0)
    m.obj = pyo.Objective(expr=sum(m.delta[c] for c in C), sense=pyo.minimize)
    by_k: dict[str, list[str]] = {k: [] for k in K}
    by_c: dict[str, list[str]] = {c: [] for c in C}
    for k, c in elig:
        by_k[k].append(c)
        by_c[c].append(k)
    m.demand = pyo.Constraint(K, T, rule=lambda m, k, t: sum(m.y[k, c, t] for c in by_k[k]) == D.get((k, t), 0.0))
    m.capacity = pyo.Constraint(C, T, rule=lambda m, c, t: (
        sum(m.y[k, c, t] for k in by_c[c]) <= (1 - o[c, t]) * float(ch.at[c, "capacity_per_hour"])
        * (inp.capacity_haircut if o[c, t] == 0 else 1.0) + m.delta[c]) if by_c[c] else pyo.Constraint.Skip)
    sol = solve_pyomo(m, policy)
    if not sol.ok:
        return {"solve": sol.to_dict()}
    return {"solve": sol.to_dict(), "total_extra_capacity_per_hour": round(sol.objective or 0.0, 2),
            "by_channel": {c: round(pyo.value(m.delta[c]), 2) for c in C if pyo.value(m.delta[c]) > 1e-6}}
