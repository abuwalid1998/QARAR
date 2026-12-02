"""M1 intraday flow forecasting (B3.1 "Forecast").

Champion: LightGBM quantile regression (P10/P50/P90) on calendar, salary-day, intraday-bucket and
lagged-flow features. Challenger: seasonal-naive (same bucket, previous k weekdays). Monte Carlo
draws S correlated paths of the net cumulative position NCP(s, t) from the forecast quantiles.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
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
    inflow: dict[float, np.ndarray]   # quantile -> (buckets,) for the first forecast day
    outflow: dict[float, np.ndarray]
    model: str
    bucket_minutes: int = 60
    by_day: list[dict] = field(default_factory=list)  # [{date, inflow: {q: arr}, outflow: {q: arr}}] for 1..5 days

    def day(self, i: int) -> FlowForecast:
        d = self.by_day[i]
        return FlowForecast(self.buckets, d["inflow"], d["outflow"], self.model, self.bucket_minutes)

    def to_dict(self) -> dict:
        return {"model": self.model, "buckets": self.buckets, "bucket_minutes": self.bucket_minutes,
                "days": [d["date"] for d in self.by_day],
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
def _history(seed: int, n_participants: int, buckets: int) -> pd.DataFrame:
    return synthetic.intraday_flow_history(n_participants=n_participants, seed=seed, buckets=buckets)


@lru_cache(maxsize=8)
def _train(seed: int, n_participants: int, buckets: int = 24) -> dict[tuple[str, float], lgb.Booster]:
    hist = _features(_history(seed, n_participants, buckets))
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


def _business_days_after(last: date, n: int, weekend: tuple[int, ...]) -> list[date]:
    out, d = [], last
    while len(out) < n:
        d += timedelta(days=1)
        if d.weekday() not in weekend:
            out.append(d)
    return out


def forecast_participant(institution_id: str = "BANK01", *, seed: int = 7, n_participants: int = 5,
                         model: str = "lgbm_quantile", buckets: int = 24, horizon_days: int = 1,
                         weekend: tuple[int, ...] | None = None) -> FlowForecast:
    """Quantile forecast for the next ``horizon_days`` business days (BR-LPR-01: 1-5 days, 15-60 minute buckets).

    Days beyond the first are forecast recursively: where an actual lag is not yet known, the P50 forecast of
    that day stands in for it.
    """
    from ..core.config import get_settings

    weekend = get_settings().weekend if weekend is None else weekend
    hist = _history(seed, n_participants, buckets)
    h = hist[hist.institution_id == institution_id].sort_values(["date", "bucket"])
    if h.empty:
        raise ValueError(f"no flow history for {institution_id}")
    days = sorted(h.date.unique())
    known: dict[str, dict[str, np.ndarray]] = {d: {c: h[h.date == d][c].to_numpy() for c in ("inflow", "outflow")}
                                               for d in days[-14:]}
    targets = _business_days_after(date.fromisoformat(days[-1]), max(1, min(5, horizon_days)), weekend)
    bucket_minutes = 1440 // buckets
    if model == "seasonal_naive":
        by_day = []
        for t in targets:
            same_dow = [d for d in days[-28:] if date.fromisoformat(d).weekday() == t.weekday()] or days[-10:]
            q = {c: {qq: np.quantile(np.stack([known.get(d, {c: h[h.date == d][c].to_numpy()})[c] for d in same_dow]), qq, axis=0)
                     for qq in QUANTILES} for c in ("inflow", "outflow")}
            by_day.append({"date": t.isoformat(), **q})
        return FlowForecast(buckets, by_day[0]["inflow"], by_day[0]["outflow"], "seasonal_naive", bucket_minutes, by_day)
    models = _train(seed, n_participants, buckets)
    by_day = []
    recent = days[-1]
    for t in targets:
        week_key = (t - timedelta(days=7)).isoformat()
        salary = 1.0 if t.day in (1, 2, 28, 29, 30) else 0.0
        day_res: dict[str, dict[float, np.ndarray]] = {}
        for col in ("inflow", "outflow"):
            lag_day = known[recent][col]
            lag_week = known.get(week_key, known[recent])[col]
            X = np.column_stack([np.arange(buckets), np.full(buckets, t.weekday()), np.full(buckets, salary), lag_day, lag_week])
            preds = {q: np.maximum(models[(col, q)].predict(X), 0.0) for q in QUANTILES}
            day_res[col] = {0.1: np.minimum(preds[0.1], preds[0.5]), 0.5: preds[0.5],
                            0.9: np.maximum(preds[0.9], preds[0.5])}  # non-crossing quantiles
        by_day.append({"date": t.isoformat(), **day_res})
        known[t.isoformat()] = {c: day_res[c][0.5] for c in ("inflow", "outflow")}
        recent = t.isoformat()
    return FlowForecast(buckets, by_day[0]["inflow"], by_day[0]["outflow"], "lgbm_quantile", bucket_minutes, by_day)


def sample_ncp_paths(fc: FlowForecast, n_paths: int, seed: int, *, volume_shock: float = 1.0,
                     common_factor_weight: float = 0.5, outflow_schedule: np.ndarray | None = None,
                     common: np.ndarray | None = None) -> np.ndarray:
    """Draw S paths of the net cumulative position NCP(s,t) = cumsum(inflow - outflow).

    Each bucket's flow is lognormal-ish around P50 with dispersion implied by the P10-P90 range,
    correlated through a common daily factor (a busy day is busy in every bucket).
    """
    rng = np.random.default_rng(seed)
    T = fc.buckets
    common = rng.standard_normal((n_paths, 1)) if common is None else common.reshape(n_paths, 1)  # shared across participants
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
    models = _train(seed, 5, 24)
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
