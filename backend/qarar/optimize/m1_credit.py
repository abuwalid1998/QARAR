"""M1 intraday credit and collateral recommendation (BR-LPR-08, Regulator Edition).

For participants whose intraday liquidity need may exceed what they hold, recommend central-bank intraday credit
lines and the collateral to pledge for them.

min  sum_i w_i s_i  +  sum_{i,c} f_c z_{i,c}  +  r sum_i l_i
s.t. s_i >= N_i - A_i - l_i                       for all i  (uncovered need at the chosen quantile)
     l_i <= sum_c (1 - h_c) z_{i,c}               for all i  (credit fully collateralised after haircuts)
     z_{i,c} <= Q_{i,c}                           for all i, c  (eligible holdings)
     l_i <= kappa * A_i                           for all i  (per-participant cap, multiple of own liquidity)
     sum_i l_i <= L_max                           (central bank's system-wide intraday credit appetite)
     sum_i z_{i,c} <= theta_c sum_{i,c'} z_{i,c'} for lower-quality classes (concentration of the collateral pool)
     s, z, l >= 0

N_i is participant i's peak intraday liquidity need at the chosen quantile (from correlated Monte Carlo paths),
A_i its own available liquidity, w_i a systemic weight (larger participants matter more for the system). The dual
of the system cap is the marginal value of one more unit of central-bank credit capacity; the duals of the holdings
rows show which collateral is scarce.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import pyomo.environ as pyo

from .common import SolverPolicy, solve_pyomo

COLLATERAL = {  # class -> (haircut, annual opportunity cost as a daily fee rate, max share of the pledged pool)
    "cb_bills": (0.01, 0.00002, 1.0),
    "govt_bonds": (0.03, 0.00003, 1.0),
    "covered_bonds": (0.08, 0.00006, 0.4),
    "corporate_bonds": (0.15, 0.0001, 0.25),
}


@dataclass
class CreditPolicy:
    system_cap: float = 120.0            # USD m, total intraday credit the central bank will extend
    participant_cap_multiple: float = 1.0  # l_i <= multiple x own available liquidity
    credit_rate: float = 0.00001         # fee per unit of credit per day
    shortfall_weight: float = 1.0
    collateral: dict[str, tuple[float, float, float]] = field(default_factory=lambda: dict(COLLATERAL))


def optimize(part: pd.DataFrame, holdings: pd.DataFrame, pol: CreditPolicy, policy: SolverPolicy | None = None) -> dict[str, Any]:
    """``part``: institution_id, need (USD m), available, weight. ``holdings``: institution_id, collateral, amount."""
    policy = policy or SolverPolicy()
    P = list(part.institution_id)
    C = list(pol.collateral)
    pr = part.set_index("institution_id")
    Q = {(i, c): 0.0 for i in P for c in C}
    for r in holdings.itertuples():
        if r.institution_id in pr.index and r.collateral in pol.collateral:
            Q[r.institution_id, r.collateral] += float(r.amount)
    m = pyo.ConcreteModel("m1_intraday_credit")
    m.l = pyo.Var(P, within=pyo.NonNegativeReals)
    m.s = pyo.Var(P, within=pyo.NonNegativeReals)
    m.z = pyo.Var(P, C, within=pyo.NonNegativeReals)
    gap = {i: max(0.0, float(pr.at[i, "need"]) - float(pr.at[i, "available"])) for i in P}
    m.obj = pyo.Objective(
        expr=sum(pol.shortfall_weight * float(pr.at[i, "weight"]) * m.s[i] for i in P)
        + sum(pol.collateral[c][1] * m.z[i, c] for i in P for c in C) + pol.credit_rate * sum(m.l[i] for i in P),
        sense=pyo.minimize)
    m.shortfall = pyo.Constraint(P, rule=lambda m, i: m.s[i] >= gap[i] - m.l[i])
    m.cover = pyo.Constraint(P, rule=lambda m, i: m.l[i] <= sum((1 - pol.collateral[c][0]) * m.z[i, c] for c in C))
    m.holdings = pyo.Constraint(P, C, rule=lambda m, i, c: m.z[i, c] <= Q[i, c])
    m.cap_i = pyo.Constraint(P, rule=lambda m, i: m.l[i] <= pol.participant_cap_multiple * float(pr.at[i, "available"]))
    m.cap_sys = pyo.Constraint(expr=sum(m.l[i] for i in P) <= pol.system_cap)
    pool = sum(m.z[i, c] for i in P for c in C)
    m.conc = pyo.Constraint([c for c in C if pol.collateral[c][2] < 1.0],
                            rule=lambda m, c: sum(m.z[i, c] for i in P) <= pol.collateral[c][2] * pool)
    sol = solve_pyomo(m, policy, duals=True)
    res: dict[str, Any] = {"solve": sol.to_dict()}
    if not sol.ok:
        return res
    rows = []
    for i in P:
        li = float(pyo.value(m.l[i]))
        rows.append({"institution_id": i, "need": round(float(pr.at[i, "need"]), 3), "available": round(float(pr.at[i, "available"]), 3),
                     "gap": round(gap[i], 3), "credit_line": round(li, 3), "uncovered": round(float(pyo.value(m.s[i])), 3),
                     "collateral": {c: round(float(pyo.value(m.z[i, c])), 3) for c in C if pyo.value(m.z[i, c]) > 1e-6},
                     "binding_participant_cap": abs(li - pol.participant_cap_multiple * float(pr.at[i, "available"])) < 1e-6 and li > 0})
    rows.sort(key=lambda r: -r["gap"])
    by_class = {c: round(sum(float(pyo.value(m.z[i, c])) for i in P), 3) for c in C}
    hold_duals: dict[str, float] = {}
    for (i, c), con in m.holdings.items():
        d = abs(m.dual.get(con, 0.0) or 0.0)
        hold_duals[c] = hold_duals.get(c, 0.0) + d
    total_line = sum(r["credit_line"] for r in rows)
    res.update({
        "participants": rows,
        "total_credit": round(total_line, 3),
        "total_gap": round(sum(gap.values()), 3),
        "uncovered": round(sum(r["uncovered"] for r in rows), 3),
        "collateral_by_class": by_class,
        "system_cap_dual": round(abs(m.dual.get(m.cap_sys, 0.0) or 0.0), 6),
        "system_cap_binding": abs(total_line - pol.system_cap) < 1e-6,
        "collateral_scarcity": {c: round(v, 6) for c, v in sorted(hold_duals.items(), key=lambda x: -x[1])},
    })
    return res


def residual_breach(usage_paths: dict[str, np.ndarray], available: dict[str, float], lines: dict[str, float]) -> dict[str, float]:
    """Probability that peak usage still exceeds own liquidity plus the recommended credit line, per participant."""
    return {i: round(float((u.max(axis=1) > available[i] + lines.get(i, 0.0)).mean()), 5) for i, u in usage_paths.items()}
