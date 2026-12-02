"""M3 alert scoring (B3.3 "Forecast", BR-AML-01).

Gradient-boosting classifier (LightGBM) on transaction, customer and graph features, calibrated with
isotonic regression on a hold-out set. Reason codes are TreeSHAP contributions (LightGBM
``pred_contrib``), so each score explains which features drove it.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from ..data import synthetic

FEATURES = ["amount_zscore", "customer_risk", "cross_border_share", "txn_velocity", "network_degree",
            "hops_to_known_bad", "prior_alerts_90d", "is_trade", "is_mule"]


def _X(df: pd.DataFrame) -> np.ndarray:
    return np.column_stack([
        df.amount_zscore, df.customer_risk, df.cross_border_share, df.txn_velocity, df.network_degree,
        df.hops_to_known_bad, df.prior_alerts_90d, (df.scenario_code == "TBML-31").astype(float),
        (df.scenario_code == "MULE-61").astype(float),
    ]).astype(float)


@dataclass
class AmlModel:
    booster: lgb.Booster
    calibrator: IsotonicRegression
    auc: float
    avg_precision: float


@lru_cache(maxsize=4)
def train(seed: int = 7) -> AmlModel:
    hist = synthetic.aml_history(seed=seed)
    X, y = _X(hist), hist.suspicious.to_numpy()
    n = len(hist)
    a, b = int(n * 0.6), int(n * 0.8)
    params = {"objective": "binary", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 40,
              "verbose": -1, "seed": seed, "deterministic": True, "force_row_wise": True, "num_threads": 1}
    booster = lgb.train(params, lgb.Dataset(X[:a], y[:a]), num_boost_round=200)
    cal = IsotonicRegression(out_of_bounds="clip", y_min=0.001, y_max=0.999).fit(booster.predict(X[a:b]), y[a:b])
    p_test = cal.predict(booster.predict(X[b:]))
    return AmlModel(booster, cal, float(roc_auc_score(y[b:], p_test)), float(average_precision_score(y[b:], p_test)))


def score(alerts: pd.DataFrame, seed: int = 7, top_reasons: int = 3) -> pd.DataFrame:
    m = train(seed)
    X = _X(alerts)
    raw = m.booster.predict(X)
    p = m.calibrator.predict(raw)
    contrib = m.booster.predict(X, pred_contrib=True)[:, :-1]
    out = alerts.copy()
    out["p_suspicious"] = np.round(p, 4)
    out["reason_codes"] = [
        [{"feature": FEATURES[i], "shap": round(float(row[i]), 4)} for i in np.argsort(-row)[:top_reasons] if row[i] > 0]
        for row in contrib
    ]
    return out
