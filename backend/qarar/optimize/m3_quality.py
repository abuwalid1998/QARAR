"""M3 triage-quality back-test (BR-AML-07, OBJ-5).

Replays several periods of alerts whose true outcome is known (closed cases) and compares the optimizer with
the first-in-first-out status quo on the measures the business tracks:

* hit rate: confirmed suspicious cases among investigated alerts; the false-positive rate is its complement;
* confirmed coverage: share of all later-confirmed suspicious alerts that were investigated within the period
  (inside SLA). This is the OBJ-5 KPI, with a pilot target of +25% vs FIFO;
* SLA breaches: alerts left uninvestigated although their SLA expires inside the period;
* mandatory coverage, which must be 100% for the optimizer.

On real data the periods are rolling-origin windows of closed alerts; here they come from the synthetic generator
with outcomes drawn from the same latent risk that produces the features.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ..data import synthetic as syn
from ..forecast import aml as f_aml
from . import m3_aml
from .common import SolverPolicy


def _measure(sel: set[str], al: pd.DataFrame, truth: pd.Series, horizon_h: float) -> dict[str, float]:
    inv = al[al.alert_id.isin(sel)]
    confirmed_inv = int(truth[inv.alert_id].sum())
    confirmed_all = int(truth.sum())
    breaches = int(((~al.alert_id.isin(sel)) & (al.sla_hours_left <= horizon_h)).sum())
    mand = al[al.mandatory_flag]
    return {"investigated": len(inv), "confirmed": confirmed_inv,
            "hit_rate": round(confirmed_inv / len(inv), 4) if len(inv) else 0.0,
            "false_positive_rate": round(1 - confirmed_inv / len(inv), 4) if len(inv) else 0.0,
            "confirmed_coverage": round(confirmed_inv / confirmed_all, 4) if confirmed_all else 1.0,
            "sla_breaches": breaches,
            "mandatory_coverage": round(float(mand.alert_id.isin(sel).mean()), 4) if len(mand) else 1.0}


def backtest(*, periods: int = 8, n_alerts: int = 200, n_analysts: int = 10, horizon_h: float = 24.0, seed: int = 1,
             policy: SolverPolicy | None = None) -> dict[str, Any]:
    policy = policy or SolverPolicy(time_limit_s=10, mip_gap=0.02)
    an = syn.analysts(n_analysts, seed=7)
    rows = []
    for w in range(periods):
        raw = syn.aml_alerts(n_alerts, seed=seed * 1000 + w)
        rng = syn.rng_for(seed * 1000 + w, "truth")
        truth = pd.Series(rng.random(len(raw)) < syn._aml_truth(raw).to_numpy(), index=raw.alert_id.to_numpy())
        al = f_aml.score(raw)
        links = syn.transaction_links(al, seed=seed * 1000 + w)
        opt = m3_aml.triage(al, an, horizon_h=horizon_h, links=links, policy=policy, seed=w)
        if "assignments" not in opt:
            rows.append({"period": w + 1, "status": "infeasible"})
            continue
        sel_opt = {a["alert_id"] for a in opt["assignments"] if a["selected"]}
        sel_fifo = set(opt["fifo_baseline"]["selected_ids"])
        rows.append({"period": w + 1, "status": "ok", "confirmed_total": int(truth.sum()),
                     "optimizer": _measure(sel_opt, al, truth, horizon_h), "fifo": _measure(sel_fifo, al, truth, horizon_h)})
    ok = [r for r in rows if r["status"] == "ok"]

    def avg(who: str, k: str) -> float:
        return float(np.mean([r[who][k] for r in ok])) if ok else 0.0

    def tot(who: str, k: str) -> int:
        return int(sum(r[who][k] for r in ok))

    cov_o, cov_f = avg("optimizer", "confirmed_coverage"), avg("fifo", "confirmed_coverage")
    return {
        "periods": rows,
        "summary": {
            "optimizer": {k: round(avg("optimizer", k), 4) for k in ("hit_rate", "false_positive_rate", "confirmed_coverage", "mandatory_coverage")}
            | {"sla_breaches": tot("optimizer", "sla_breaches"), "confirmed": tot("optimizer", "confirmed")},
            "fifo": {k: round(avg("fifo", k), 4) for k in ("hit_rate", "false_positive_rate", "confirmed_coverage", "mandatory_coverage")}
            | {"sla_breaches": tot("fifo", "sla_breaches"), "confirmed": tot("fifo", "confirmed")},
            "confirmed_coverage_uplift_pct": round(100 * (cov_o / cov_f - 1), 2) if cov_f else None,
            "obj5_target_pct": 25.0,
        },
        "setup": {"periods": periods, "n_alerts": n_alerts, "n_analysts": n_analysts, "horizon_h": horizon_h},
    }
