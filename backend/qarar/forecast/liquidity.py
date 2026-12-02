"""M1 intraday flow forecasting (B3.1 "Forecast").

Champion: LightGBM quantile regression (P10/P50/P90) on calendar, salary-day, intraday-bucket and
lagged-flow features. Challenger: seasonal-naive (same bucket, previous k weekdays). Monte Carlo
draws S correlated paths of the net cumulative position NCP(s, t) from the forecast quantiles.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import norm

from ..data import synthetic

QUANTILES = (0.1, 0.5, 0.9)
FEATURES = ["bucket", "dow", "salary_day", "lag_day", "lag_week"]
Z90 = norm.ppf(0.9)


@dataclass
class FlowForecast:
    buckets: int
    inflow: dict[float, np.ndarray]   # quantile -> (buckets,)
    outflow: dict[float, np.ndarray]
    model: str

    def to_dict(self) -> dict:
        return {"model": self.model, "buckets": self.buckets,
                "inflow": {f"P{int(q * 100)}": v.round(4).tolist() for q, v in self.inflow.items()},
                "outflow": {f"P{int(q * 100)}": v.round(4).tolist() for q, v in self.outflow.items()}}


def _features(hist: pd.DataFrame) -> pd.DataFrame:
    h = hist.sort_values(["institution_id", "date", "bucket"]).copy()
    g = h.groupby(["institution_id", "bucket"])
    for col in ("inflow", "outflow"):
        h[f"{col}_lag_day"] = g[col].shift(1)
        h[f"{col}_lag_week"] = g[col].shift(7)
    return h.dropna()


@lru_cache(maxsize=8)
def _train(seed: int, n_participants: int) -> dict[tuple[str, float], lgb.Booster]:
    hist = _features(synthetic.intraday_flow_history(n_participants=n_participants, seed=seed))
    models = {}
    for col in ("inflow", "outflow"):
        X = hist[["bucket", "dow", "salary_day", f"{col}_lag_day", f"{col}_lag_week"]].to_numpy()
        y = hist[col].to_numpy()
        for q in QUANTILES:
            params = {"objective": "quantile", "alpha": q, "learning_rate": 0.08, "num_leaves": 15,
                      "min_data_in_leaf": 20, "verbose": -1, "seed": seed, "deterministic": True,
                      "force_row_wise": True, "num_threads": 1}
            models[(col, q)] = lgb.train(params, lgb.Dataset(X, y), num_boost_round=120)
    return models


def forecast_participant(institution_id: str = "BANK01", *, seed: int = 7, n_participants: int = 5,
                         model: str = "lgbm_quantile") -> FlowForecast:
    hist = synthetic.intraday_flow_history(n_participants=n_participants, seed=seed)
    h = hist[hist.institution_id == institution_id].sort_values(["date", "bucket"])
    days = sorted(h.date.unique())
    last, week = h[h.date == days[-1]], h[h.date == days[-7]]
    buckets = int(h.bucket.max()) + 1
    next_dow = (int(last.dow.iloc[0]) + 1) % 7
    if model == "seasonal_naive":
        out = {}
        for col in ("inflow", "outflow"):
            stack = np.stack([h[h.date == d][col].to_numpy() for d in days[-10:]])
            out[col] = {q: np.quantile(stack, q, axis=0) for q in QUANTILES}
        return FlowForecast(buckets, out["inflow"], out["outflow"], "seasonal_naive")
    models = _train(seed, n_participants)
    res: dict[str, dict[float, np.ndarray]] = {}
    for col in ("inflow", "outflow"):
        X = np.column_stack([np.arange(buckets), np.full(buckets, next_dow), np.zeros(buckets),
                             last[col].to_numpy(), week[col].to_numpy()])
        preds = {q: np.maximum(models[(col, q)].predict(X), 0.0) for q in QUANTILES}
        # enforce non-crossing quantiles
        p10 = np.minimum(preds[0.1], preds[0.5])
        p90 = np.maximum(preds[0.9], preds[0.5])
        res[col] = {0.1: p10, 0.5: preds[0.5], 0.9: p90}
    return FlowForecast(buckets, res["inflow"], res["outflow"], "lgbm_quantile")


def sample_ncp_paths(fc: FlowForecast, n_paths: int, seed: int, *, volume_shock: float = 1.0,
                     common_factor_weight: float = 0.5, outflow_schedule: np.ndarray | None = None) -> np.ndarray:
    """Draw S paths of the net cumulative position NCP(s,t) = cumsum(inflow - outflow).

    Each bucket's flow is lognormal-ish around P50 with dispersion implied by the P10-P90 range,
    correlated through a common daily factor (a busy day is busy in every bucket).
    """
    rng = np.random.default_rng(seed)
    T = fc.buckets
    common = rng.standard_normal((n_paths, 1))
    idio_in = rng.standard_normal((n_paths, T))
    idio_out = rng.standard_normal((n_paths, T))
    w = common_factor_weight
    z_in = np.sqrt(w) * common + np.sqrt(1 - w) * idio_in
    z_out = np.sqrt(w) * common + np.sqrt(1 - w) * idio_out
    sd_in = (fc.inflow[0.9] - fc.inflow[0.1]) / (2 * Z90)
    sd_out = (fc.outflow[0.9] - fc.outflow[0.1]) / (2 * Z90)
    inflow = np.maximum(fc.inflow[0.5] + sd_in * z_in, 0.0)
    outflow = np.maximum(fc.outflow[0.5] + sd_out * z_out, 0.0) * volume_shock
    if outflow_schedule is not None:
        outflow = outflow + outflow_schedule[None, :]
    return np.cumsum(inflow - outflow, axis=1)


def backtest_mape(seed: int = 7, institution_id: str = "BANK01") -> dict[str, float]:
    """Weighted MAPE of P50 and P90 coverage on the last 10 days (monitoring metrics, B8)."""
    hist = synthetic.intraday_flow_history(seed=seed)
    h = _features(hist[hist.institution_id == institution_id])
    models = _train(seed, 5)
    test = h[h.date >= sorted(h.date.unique())[-10]]
    out = {}
    for col in ("inflow", "outflow"):
        X = test[["bucket", "dow", "salary_day", f"{col}_lag_day", f"{col}_lag_week"]].to_numpy()
        p50 = models[(col, 0.5)].predict(X)
        p90 = models[(col, 0.9)].predict(X)
        y = test[col].to_numpy()
        out[f"{col}_wmape"] = float(np.abs(y - p50).sum() / y.sum())
        out[f"{col}_p90_coverage"] = float((y <= p90).mean())
    return out
