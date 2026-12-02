"""M4 institution risk scoring (B3.4 "Forecast", BR-SUP-01).

Composite risk score R(b) in [0, 100] from CAMELS-style dimensions plus IT/cyber, with weights set
by the supervision department. Each indicator is mapped to a 1 (strong) .. 5 (weak) sub-rating by
supervisory thresholds. An early-warning logistic adds P(rating downgrade within 12 months).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULT_WEIGHTS = {"capital": 0.2, "asset_quality": 0.2, "management": 0.15, "earnings": 0.1,
                   "liquidity": 0.15, "sensitivity": 0.05, "it_cyber": 0.15}


def _band(x: np.ndarray, cuts: list[float], higher_is_worse: bool) -> np.ndarray:
    r = np.digitize(x, cuts) + 1  # 1..len(cuts)+1
    return r if higher_is_worse else (len(cuts) + 2 - r)


def sub_ratings(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "capital": _band(df.car.to_numpy(), [0.105, 0.125, 0.15, 0.2], higher_is_worse=False),
        "asset_quality": _band(df.npl_ratio.to_numpy(), [0.03, 0.06, 0.1, 0.15], higher_is_worse=True),
        "management": df.mgmt_score.to_numpy(),
        "earnings": _band(df.roa.to_numpy(), [0.0, 0.005, 0.01, 0.02], higher_is_worse=False),
        "liquidity": _band(df.lcr.to_numpy(), [1.0, 1.2, 1.5, 2.0], higher_is_worse=False),
        "sensitivity": _band(df.fx_gap.to_numpy(), [0.05, 0.1, 0.15, 0.25], higher_is_worse=True),
        "it_cyber": df.it_cyber_score.to_numpy(),
    }, index=df.index).clip(1, 5)


def score(df: pd.DataFrame, weights: dict[str, float] | None = None) -> pd.DataFrame:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    tot = sum(w.values())
    sr = sub_ratings(df)
    composite = sum(sr[k] * v for k, v in w.items()) / tot  # 1..5
    out = df.copy()
    for k in sr.columns:
        out[f"rating_{k}"] = sr[k]
    out["composite_rating"] = composite.round(3)
    out["risk_score"] = ((composite - 1) / 4 * 100).round(2)
    z = -4.0 + 0.9 * composite + 2.5 * (df.car < 0.12) + 4.0 * df.npl_ratio
    out["p_downgrade_12m"] = (1 / (1 + np.exp(-z))).round(4)
    out["drivers"] = [
        [k for k in sorted(sr.columns, key=lambda c: -row[c]) if row[k] >= 4][:3] for _, row in sr.iterrows()
    ]
    return out
