"""M2 Credit Portfolio Optimizer (B3.2): MILP loan selection & sizing + efficient frontier.

max  sum_i (r_i - rho - PD_i LGD_i) a_i
s.t. A_min_i s_i <= a_i <= A_max_i s_i                 (sizing)
     sum a_i <= Budget                                 (budget)
     sum PD_i LGD_i a_i <= EL_max                      (expected loss)
     sum_{i in g} a_i <= theta_g sum a_i       for all g (sector concentration)
     sum_{i in o} a_i + E_o <= SOL_o            for all o (single obligor / connected party)
     sum w_i a_i <= RWA_max                            (risk-weighted assets)
     sum_{i in SME} a_i >= phi sum a_i                  (policy / fairness)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import pyomo.environ as pyo

from ..forecast.credit import effective_return
from .common import SolverPolicy, solve_pyomo


@dataclass
class CreditLimits:
    budget: float = 60.0                 # USD millions
    el_max: float = 0.6                  # expected loss cap, USD millions
    sector_cap: float = 0.20             # max share of funded amount per sector
    region_cap: float | None = 0.45      # optional max share per region
    single_obligor_limit: float = 4.0    # incl. existing exposure, USD millions
    rwa_max: float = 50.0
    sme_min_share: float = 0.25
    funding_cost: float = 0.045
    locked: dict[str, float] = field(default_factory=dict)  # BR-CPO-07: already approved loans


LIMIT_LABELS = {
    "budget": ("Lending budget", "ميزانية الإقراض"), "el": ("Expected-loss limit", "حد الخسارة المتوقعة"),
    "rwa": ("RWA limit", "حد الأصول المرجحة بالمخاطر"), "sme": ("Minimum SME share", "الحد الأدنى لحصة المنشآت الصغيرة"),
    "sector": ("Sector concentration", "تركز قطاعي"), "region": ("Regional concentration", "تركز إقليمي"),
    "obligor": ("Single-obligor limit", "حد العميل الواحد"),
}


def _build(apps: pd.DataFrame, lim: CreditLimits, exposures: dict[str, float]) -> pyo.ConcreteModel:
    idx = list(apps.application_id)
    a_ = apps.set_index("application_id")
    r = dict(zip(idx, effective_return(apps)))
    el = dict(zip(idx, apps.pd * apps.lgd))
    margin = {i: r[i] - lim.funding_cost - el[i] for i in idx}
    m = pyo.ConcreteModel("m2_credit_allocation")
    m.I = pyo.Set(initialize=idx)
    m.s = pyo.Var(m.I, within=pyo.Binary)
    m.a = pyo.Var(m.I, within=pyo.NonNegativeReals)
    m.obj = pyo.Objective(expr=sum(margin[i] * m.a[i] for i in idx), sense=pyo.maximize)
    m.size_lo = pyo.Constraint(m.I, rule=lambda m, i: float(a_.at[i, "amount_min"]) * m.s[i] <= m.a[i])
    m.size_hi = pyo.Constraint(m.I, rule=lambda m, i: m.a[i] <= float(a_.at[i, "amount_max"]) * m.s[i])
    total = sum(m.a[i] for i in idx)
    m.budget = pyo.Constraint(expr=total <= lim.budget)
    m.el = pyo.Constraint(expr=sum(el[i] * m.a[i] for i in idx) <= lim.el_max)
    m.rwa = pyo.Constraint(expr=sum(float(a_.at[i, "risk_weight"]) * m.a[i] for i in idx) <= lim.rwa_max)
    m.sme = pyo.Constraint(expr=sum(m.a[i] for i in idx if bool(a_.at[i, "sme"])) >= lim.sme_min_share * total)
    members = {col: apps.groupby(col)["application_id"].apply(list).to_dict()
               for col in ("sector", "region", "obligor_group")}
    m.sector = pyo.Constraint(sorted(members["sector"]), rule=lambda m, g: sum(m.a[i] for i in members["sector"][g])
                              <= lim.sector_cap * total)
    if lim.region_cap is not None:
        m.region = pyo.Constraint(sorted(members["region"]), rule=lambda m, g: sum(
            m.a[i] for i in members["region"][g]) <= lim.region_cap * total)
    m.obligor = pyo.Constraint(sorted(members["obligor_group"]), rule=lambda m, o: sum(
        m.a[i] for i in members["obligor_group"][o]) + exposures.get(o, 0.0)
        <= max(lim.single_obligor_limit, exposures.get(o, 0.0)))
    for app_id, amt in lim.locked.items():
        if app_id in a_.index:
            m.s[app_id].fix(1)
            m.a[app_id].fix(float(amt))
    m._margin = margin  # type: ignore[attr-defined]
    m._el = el  # type: ignore[attr-defined]
    return m


def _summary(m: pyo.ConcreteModel, apps: pd.DataFrame, lim: CreditLimits) -> dict[str, Any]:
    a_ = apps.set_index("application_id")
    amt = {i: float(pyo.value(m.a[i])) for i in m.I}
    funded = {i: v for i, v in amt.items() if v > 1e-6}
    tot = sum(funded.values())
    el = sum(m._el[i] * v for i, v in funded.items())
    rwa = sum(float(a_.at[i, "risk_weight"]) * v for i, v in funded.items())
    sme = sum(v for i, v in funded.items() if bool(a_.at[i, "sme"]))
    by = lambda col: {k: round(sum(v for i, v in funded.items() if a_.at[i, col] == k), 4)  # noqa: E731
                      for k in sorted({a_.at[i, col] for i in funded})}
    return {
        "funded_count": len(funded), "funded_amount": round(tot, 4),
        "expected_risk_adjusted_return": round(float(pyo.value(m.obj)), 5),
        "expected_loss": round(el, 5), "rwa": round(rwa, 4),
        "sme_share": round(sme / tot, 4) if tot else 0.0,
        "by_sector": by("sector"), "by_region": by("region"), "by_product": by("product"),
        "utilisation": {"budget": round(tot / lim.budget, 4), "el": round(el / lim.el_max, 4),
                        "rwa": round(rwa / lim.rwa_max, 4)},
        "_amounts": funded,
    }


def _binding(m: pyo.ConcreteModel, tol: float = 1e-5) -> list[dict[str, Any]]:
    out = []
    for name in ("budget", "el", "rwa", "sme", "sector", "region", "obligor"):
        comp = getattr(m, name, None)
        if comp is None:
            continue
        for c in comp.values():
            body = pyo.value(c.body)
            bound = c.upper if c.upper is not None else c.lower
            if bound is None:
                continue
            b = pyo.value(bound)
            if abs(body - b) <= tol * max(1.0, abs(b)):
                out.append({"constraint": c.name, "family": name, "label_en": LIMIT_LABELS[name][0],
                            "label_ar": LIMIT_LABELS[name][1]})
    return out


def baseline_first_come(apps: pd.DataFrame, lim: CreditLimits) -> dict[str, Any]:
    """Deal-by-deal baseline: fund applications in arrival order at max amount until the budget is used."""
    margin = effective_return(apps) - lim.funding_cost - apps.pd.to_numpy() * apps.lgd.to_numpy()
    spent = ret = el = 0.0
    for amax, mg, e in zip(apps.amount_max, margin, apps.pd * apps.lgd):
        if spent + amax > lim.budget:
            continue
        spent += amax
        ret += mg * amax
        el += e * amax
    return {"funded_amount": round(float(spent), 4), "expected_risk_adjusted_return": round(float(ret), 5),
            "expected_loss": round(float(el), 5)}


def optimize(apps: pd.DataFrame, lim: CreditLimits, exposures: dict[str, float] | None = None,
             policy: SolverPolicy | None = None, *, frontier_points: int = 7, relax_pct: float = 0.10) -> dict[str, Any]:
    policy = policy or SolverPolicy()
    exposures = exposures or {}
    m = _build(apps, lim, exposures)
    sol = solve_pyomo(m, policy)
    res: dict[str, Any] = {"solve": sol.to_dict(), "limits": lim.__dict__ | {"locked": lim.locked}}
    if not sol.ok:
        res["explanation"] = "No allocation satisfies all limits (check SME minimum, locked loans and budget)."
        return res
    summary = _summary(m, apps, lim)
    amounts = summary.pop("_amounts")
    base = baseline_first_come(apps, lim)
    res["summary"] = summary
    res["baseline_first_come"] = base
    if base["expected_risk_adjusted_return"] > 0:
        res["uplift_vs_baseline_pct"] = round(100 * (summary["expected_risk_adjusted_return"]
                                                     / base["expected_risk_adjusted_return"] - 1), 2)
    a_ = apps.set_index("application_id")
    r = dict(zip(apps.application_id, effective_return(apps)))
    res["allocation"] = sorted([
        {"application_id": i, "amount": round(v, 4), "amount_max": float(a_.at[i, "amount_max"]),
         "product": a_.at[i, "product"], "sector": a_.at[i, "sector"], "region": a_.at[i, "region"],
         "sme": bool(a_.at[i, "sme"]), "pd": float(a_.at[i, "pd"]), "lgd": float(a_.at[i, "lgd"]),
         "return_rate": round(float(r[i]), 5), "margin": round(float(m._margin[i]), 5),
         "reason_codes": a_.at[i, "reason_codes"] if "reason_codes" in a_.columns else []}
        for i, v in amounts.items()], key=lambda x: -x["margin"])
    binding = _binding(m)
    res["binding_constraints"] = binding
    # B8: for MILPs, re-solve with each binding limit relaxed by 10% to show its cost
    sens = []
    for fam in sorted({b["family"] for b in binding} & {"budget", "el", "rwa", "sme", "sector", "obligor"}):
        relaxed = CreditLimits(**{**lim.__dict__})
        if fam == "budget":
            relaxed.budget *= 1 + relax_pct
        elif fam == "el":
            relaxed.el_max *= 1 + relax_pct
        elif fam == "rwa":
            relaxed.rwa_max *= 1 + relax_pct
        elif fam == "sme":
            relaxed.sme_min_share *= 1 - relax_pct
        elif fam == "sector":
            relaxed.sector_cap *= 1 + relax_pct
        elif fam == "obligor":
            relaxed.single_obligor_limit *= 1 + relax_pct
        m2 = _build(apps, relaxed, exposures)
        s2 = solve_pyomo(m2, policy)
        if s2.ok and sol.objective is not None:
            sens.append({"family": fam, "label_en": LIMIT_LABELS[fam][0], "label_ar": LIMIT_LABELS[fam][1],
                         "relaxed_by_pct": relax_pct * 100,
                         "objective_gain": round((s2.objective or 0) - sol.objective, 5)})
    res["sensitivity"] = sorted(sens, key=lambda x: -x["objective_gain"])
    if frontier_points:
        res["efficient_frontier"] = efficient_frontier(apps, lim, exposures, policy, frontier_points,
                                                       current=summary, el_binding=any(b["family"] == "el" for b in binding))
    return res


def efficient_frontier(apps: pd.DataFrame, lim: CreditLimits, exposures: dict[str, float], policy: SolverPolicy,
                       points: int = 7, *, current: dict[str, Any] | None = None,
                       el_binding: bool = True) -> list[dict[str, Any]]:
    """epsilon-constraint method: re-solve while stepping EL_max (BR-CPO-05)."""
    hi = lim.el_max * 1.6 if el_binding or current is None else current["expected_loss"]
    lo = hi * 0.25
    out = []
    for eps in np.linspace(lo, hi, points):
        l2 = CreditLimits(**{**lim.__dict__, "el_max": float(eps)})
        m = _build(apps, l2, exposures)
        s = solve_pyomo(m, policy)
        if s.ok:
            summ = _summary(m, apps, l2)
            out.append({"el_max": round(float(eps), 4), "expected_loss": summ["expected_loss"],
                        "expected_risk_adjusted_return": summ["expected_risk_adjusted_return"],
                        "funded_amount": summ["funded_amount"], "current": False})
    if current:
        out.append({"el_max": lim.el_max, "expected_loss": current["expected_loss"], "current": True,
                    "expected_risk_adjusted_return": current["expected_risk_adjusted_return"],
                    "funded_amount": current["funded_amount"]})
    return sorted(out, key=lambda x: x["expected_loss"])
