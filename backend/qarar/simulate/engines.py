"""TS-08 simulate-svc: Scenario & Stress Studio engines (B3.5).

| Engine              | Method                                                     |
|---------------------|------------------------------------------------------------|
| Macro-to-credit     | Vasicek one-factor model; Gaussian macro factor shifts PD  |
| Deposit run         | Segment outflows with a common stress factor               |
| Interbank contagion | Eisenberg-Noe clearing vector + DebtRank                   |
| Payment disruption  | SimPy discrete-event replay of channel queues              |
| Reverse stress      | Bisection over shock size until a threshold breaks         |

Every engine takes an explicit seed; results are reproducible bit-for-bit (NFR-T-10).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import simpy
from scipy.stats import norm

from ..data.synthetic import BankingSystem

PCTS = (("P50", 50), ("P95", 95), ("P99", 99))


def percentiles(x: np.ndarray) -> dict[str, float]:
    return {k: round(float(np.percentile(x, q)), 4) for k, q in PCTS} | {"mean": round(float(np.mean(x)), 4)}


# ----------------------------------------------------------------------------------- macro-to-credit
def vasicek_conditional_pd(pd_: np.ndarray, rho: np.ndarray, z: np.ndarray) -> np.ndarray:
    """PD conditional on systematic factor z (z < 0 is a downturn)."""
    return norm.cdf((norm.ppf(pd_) - np.sqrt(rho) * z) / np.sqrt(1 - rho))


def credit_loss_mc(system: BankingSystem, *, paths: int = 10_000, seed: int = 1, pd_multiplier: float = 1.0,
                   lgd_add: float = 0.0, macro_shift: float = 0.0) -> dict[str, Any]:
    """Loss distribution per bank and for the system. ``macro_shift`` moves the mean of the systematic factor
    (e.g. -1.5 = a severe GDP/fiscal shock); ``pd_multiplier``/``lgd_add`` are direct PD/LGD shocks."""
    rng = np.random.default_rng(seed)
    lb = system.loan_book
    z = rng.standard_normal(paths) + macro_shift  # (S,)
    pd_ = np.clip(lb.pd.to_numpy() * pd_multiplier, 1e-6, 0.999)
    cpd = vasicek_conditional_pd(pd_[None, :], lb.rho.to_numpy()[None, :], z[:, None])
    lgd = np.clip(lb.lgd.to_numpy() + lgd_add, 0, 1)
    loss = cpd * lgd[None, :] * lb.ead.to_numpy()[None, :]  # (S, segments) large-portfolio limit
    banks = system.banks.institution_id.tolist()
    seg_bank = lb.institution_id.to_numpy()
    per_bank = {b: loss[:, seg_bank == b].sum(axis=1) for b in banks}
    cap = dict(zip(system.banks.institution_id, system.banks.capital))
    system_loss = loss.sum(axis=1)
    rows = []
    for b in banks:
        L = per_bank[b]
        rows.append({"institution_id": b, **percentiles(L), "capital": round(cap[b], 3),
                     "p_capital_depletion": round(float((L >= cap[b]).mean()), 5),
                     "capital_ratio_after_P99": round(float(1 - np.percentile(L, 99) / cap[b]), 4)})
    rows.sort(key=lambda r: -r["P99"] / r["capital"])
    return {"system": percentiles(system_loss), "per_bank": rows, "paths": paths, "seed": seed,
            "histogram": _hist(system_loss)}


# ----------------------------------------------------------------------------------------- deposit run
def deposit_run(system: BankingSystem, *, run_pct_by_segment: dict[str, float] | None = None, days: int = 5,
                paths: int = 10_000, seed: int = 1, common_factor_weight: float = 0.6) -> dict[str, Any]:
    """Daily outflow rates per segment drawn from stressed distributions, correlated via a common factor.
    ``run_pct_by_segment`` adds a stressed outflow (% of balance over the horizon) per segment."""
    rng = np.random.default_rng(seed)
    ds = system.deposit_segments
    shock = np.array([(run_pct_by_segment or {}).get(s, 0.0) / 100 for s in ds.segment])
    common = rng.standard_normal((paths, 1))
    idio = rng.standard_normal((paths, len(ds)))
    z = np.sqrt(common_factor_weight) * common + np.sqrt(1 - common_factor_weight) * idio
    rate = np.clip(ds.base_outflow.to_numpy()[None, :] * days / 5 + shock[None, :]
                   + ds.outflow_sd.to_numpy()[None, :] * np.abs(z), 0, 1)
    out = rate * ds.balance.to_numpy()[None, :]
    banks = system.banks.institution_id.tolist()
    hqla = dict(zip(system.banks.institution_id, system.banks.hqla))
    rows = []
    for b in banks:
        mask = (ds.institution_id == b).to_numpy()
        o = out[:, mask].sum(axis=1)
        gap = o - hqla[b]
        rows.append({"institution_id": b, "outflow": percentiles(o), "hqla": round(hqla[b], 3),
                     "liquidity_gap_P99": round(float(np.percentile(gap, 99)), 3),
                     "p_shortfall": round(float((gap > 0).mean()), 5)})
    rows.sort(key=lambda r: -r["p_shortfall"])
    return {"horizon_days": days, "per_bank": rows, "banks_with_shortfall_P99": sum(r["liquidity_gap_P99"] > 0 for r in rows)}


# ------------------------------------------------------------------------------- interbank contagion
def eisenberg_noe(liabilities: np.ndarray, external: np.ndarray, *, tol: float = 1e-10, max_iter: int = 10_000
                  ) -> dict[str, Any]:
    """Clearing vector p* = min(p_bar, Pi^T p* + e) by fixed-point iteration (monotone, converges).

    ``liabilities[i, j]`` = nominal amount i owes j; ``external[i]`` = external assets of i.
    """
    p_bar = liabilities.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        Pi = np.where(p_bar[:, None] > 0, liabilities / p_bar[:, None], 0.0)
    p = p_bar.copy()
    for it in range(max_iter):
        p_new = np.minimum(p_bar, Pi.T @ p + external)
        if np.max(np.abs(p_new - p)) < tol:
            p = p_new
            break
        p = p_new
    defaults = p < p_bar - 1e-9
    equity = Pi.T @ p + external - p
    return {"clearing_vector": p, "defaulted": defaults, "equity": equity, "iterations": it + 1,
            "shortfall": p_bar - p}


def debtrank(liabilities: np.ndarray, capital: np.ndarray, initial_distress: np.ndarray, max_rounds: int = 100
             ) -> np.ndarray:
    """DebtRank (Battiston et al. 2012): distress h in [0,1] propagates as relative equity loss.
    W[i, j] = min(1, exposure of j to i / capital of j)."""
    exposure = liabilities  # j's asset on i = what i owes j
    with np.errstate(divide="ignore", invalid="ignore"):
        W = np.minimum(1.0, np.where(capital[None, :] > 0, exposure / capital[None, :], 0.0))
    n = len(capital)
    h = initial_distress.astype(float).copy()
    state = np.where(h > 0, 1, 0)  # 0 undistressed, 1 distressed (propagating), 2 inactive
    for _ in range(max_rounds):
        active = state == 1
        if not active.any():
            break
        dh = W[active, :].T @ h[active]
        h_new = np.minimum(1.0, h + dh * (state != 2))
        newly = (h_new > 0) & (state == 0)
        state[active] = 2
        state[newly] = 1
        h = h_new
    return h[:n]


def contagion(system: BankingSystem, *, failed: list[str] | None = None, external_shock_pct: float = 0.0,
              seed: int = 1) -> dict[str, Any]:
    """Default cascade from failing institutions and/or an external-asset shock (BR-SCN-03)."""
    banks = system.banks
    ids = banks.institution_id.tolist()
    ext = banks.external_assets.to_numpy() * (1 - external_shock_pct / 100)
    L = system.exposures
    # liabilities to outside creditors (deposits) are senior here; we model the interbank layer with the
    # banks' capital as the buffer: external assets net of non-interbank liabilities = capital + interbank liab.
    net_ext = banks.capital.to_numpy() + L.sum(axis=1) - L.sum(axis=0) + (ext - banks.external_assets.to_numpy())
    failed = failed or []
    for f in failed:
        if f in ids:
            net_ext[ids.index(f)] = -1e12  # wiped out
    en = eisenberg_noe(L, np.maximum(net_ext, 0.0))
    initial = np.zeros(len(ids))
    for f in failed:
        if f in ids:
            initial[ids.index(f)] = 1.0
    if external_shock_pct:
        initial = np.maximum(initial, np.clip((banks.external_assets.to_numpy() - ext) / banks.capital.to_numpy(), 0, 1))
    dr = debtrank(L, banks.capital.to_numpy(), initial)
    order = np.argsort(-dr)
    affected = [{"institution_id": ids[i], "debtrank_distress": round(float(dr[i]), 4),
                 "en_default": bool(en["defaulted"][i]), "payment_shortfall": round(float(en["shortfall"][i]), 3),
                 "initially_failed": ids[i] in failed}
                for i in order if dr[i] > 1e-6 or en["defaulted"][i]]
    system_loss = float(en["shortfall"].sum())
    edges = [{"from": ids[i], "to": ids[j], "amount": round(float(L[i, j]), 3)}
             for i in range(len(ids)) for j in range(len(ids)) if L[i, j] > 0]
    return {"affected": affected, "defaults": int(en["defaulted"].sum()), "system_payment_shortfall": round(system_loss, 3),
            "system_debtrank": round(float((dr * banks.capital.to_numpy()).sum() / banks.capital.sum()), 4),
            "en_iterations": en["iterations"], "network": {"nodes": ids, "edges": edges}}


# -------------------------------------------------------------------------------- payment disruption
def payment_queue_des(load: dict[str, np.ndarray], capacity: dict[str, np.ndarray], *, seed: int = 1,
                      minutes_per_hour: int = 60) -> dict[str, Any]:
    """SimPy discrete-event replay: per channel, minute-level Poisson arrivals at the planned hourly load,
    served at the channel's capacity. Reports queue peaks and backlog carried past the horizon."""
    rng = np.random.default_rng(seed)
    env = simpy.Environment()
    stats: dict[str, dict[str, float]] = {}

    def channel(c: str):
        q = 0.0
        peak = 0.0
        served = arrived = 0.0
        wait_area = 0.0
        H = len(load[c])
        for h in range(H):
            lam = load[c][h] / minutes_per_hour
            mu = capacity[c][h] / minutes_per_hour
            for _ in range(minutes_per_hour):
                a = float(rng.poisson(lam)) if lam > 0 else 0.0
                arrived += a
                q += a
                s = min(q, mu)
                q -= s
                served += s
                wait_area += q
                peak = max(peak, q)
                yield env.timeout(1)
        stats[c] = {"arrived": round(arrived, 1), "served": round(served, 1), "backlog_end": round(q, 1),
                    "queue_peak": round(peak, 1),
                    "avg_wait_minutes": round(wait_area / arrived, 3) if arrived else 0.0}

    for c in load:
        env.process(channel(c))
    env.run()
    return {"channels": stats, "total_backlog": round(sum(s["backlog_end"] for s in stats.values()), 1)}


def reroute_monte_carlo(load_by_type: dict[str, dict[str, np.ndarray]], unrouted_by_type: dict[str, np.ndarray],
                        capacity: dict[str, np.ndarray], avg_value: dict[str, float], *, paths: int = 10_000,
                        seed: int = 1, type_sd: float = 0.12, common_sd: float = 0.08) -> dict[str, Any]:
    """UC-01 step 4: stress the reroute plan with volume uncertainty (common + per-payment-type lognormal
    factors). Overflow above each channel's capacity becomes unroutable volume on that path."""
    rng = np.random.default_rng(seed)
    types = sorted({t for c in load_by_type.values() for t in c} | set(unrouted_by_type))
    C = sorted(load_by_type)
    T = len(next(iter(capacity.values())))
    f = np.exp(rng.normal(0, common_sd, (paths, 1)) + rng.normal(0, type_sd, (paths, len(types))))  # (S, types)
    unrouted_vol = np.zeros(paths)
    unrouted_val = np.zeros(paths)
    for c in C:
        L = np.zeros((len(types), T))
        for ti, t in enumerate(types):
            if t in load_by_type[c]:
                L[ti] = load_by_type[c][t]
        tot = f @ L  # (S, T)
        over = np.maximum(tot - capacity[c][None, :], 0.0)
        unrouted_vol += over.sum(axis=1)
        # attribute overflow value pro-rata to the type mix on the channel
        mix_val = np.array([avg_value.get(t, 0.0) for t in types])
        with np.errstate(divide="ignore", invalid="ignore"):
            avg = np.where(L.sum(axis=0) > 0, (mix_val[:, None] * L).sum(axis=0) / L.sum(axis=0), 0.0)
        unrouted_val += (over * avg[None, :]).sum(axis=1)
    for ti, t in enumerate(types):
        if t in unrouted_by_type:
            base = unrouted_by_type[t].sum()
            unrouted_vol += f[:, ti] * base
            unrouted_val += f[:, ti] * base * avg_value.get(t, 0.0)
    return {"paths": paths, "seed": seed, "unrouted_volume": percentiles(unrouted_vol),
            "unrouted_value_musd": percentiles(unrouted_val), "p_any_unrouted": round(float((unrouted_vol > 1).mean()), 5),
            "histogram": _hist(unrouted_vol)}


# --------------------------------------------------------------------------------------- reverse stress
def reverse_stress(metric: Callable[[float], float], threshold: float, lo: float, hi: float, *, tol: float = 1e-3,
                   max_iter: int = 60) -> dict[str, Any]:
    """Smallest shock s in [lo, hi] with metric(s) >= threshold, assuming metric is non-decreasing (BR-SCN-06)."""
    f_lo, f_hi = metric(lo), metric(hi)
    if f_lo >= threshold:
        return {"breaking_shock": lo, "metric_at_shock": f_lo, "iterations": 0, "found": True}
    if f_hi < threshold:
        return {"breaking_shock": None, "metric_at_max": f_hi, "iterations": 0, "found": False}
    trace = []
    for i in range(max_iter):
        mid = (lo + hi) / 2
        v = metric(mid)
        trace.append({"shock": round(mid, 6), "metric": round(v, 6)})
        if v >= threshold:
            hi = mid
        else:
            lo = mid
        if hi - lo < tol:
            break
    return {"breaking_shock": round(hi, 6), "metric_at_shock": round(metric(hi), 6), "iterations": i + 1,
            "found": True, "trace": trace}


def _hist(x: np.ndarray, bins: int = 30) -> dict[str, list[float]]:
    counts, edges = np.histogram(x, bins=bins)
    return {"edges": np.round(edges, 3).tolist(), "counts": counts.astype(int).tolist()}


def to_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(rows)
