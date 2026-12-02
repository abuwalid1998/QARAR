"""M2 credit scoring (B3.2 "Forecast", BR-CPO-01).

PD champion: logistic-regression scorecard (regulator-friendly), with reason codes from the signed
contribution of each standardised feature. LGD: beta-style regression on collateral and product,
fitted on the logit scale. EAD = drawn amount (term commitments).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

from ..data import synthetic

PD_FEATURES = ["dti", "years_history", "collateral_coverage", "prior_delinquencies", "income_volatility", "sme",
               "region_gaza", "region_south"]
REASON_TEXT = {
    "dti": ("High debt-to-income", "نسبة دين إلى دخل مرتفعة"),
    "years_history": ("Short credit history", "تاريخ ائتماني قصير"),
    "collateral_coverage": ("Low collateral coverage", "تغطية ضمانات منخفضة"),
    "prior_delinquencies": ("Prior delinquencies", "تعثرات سابقة"),
    "income_volatility": ("Volatile income", "دخل متذبذب"),
    "sme": ("SME segment risk", "مخاطر قطاع المنشآت الصغيرة"),
    "region_gaza": ("Regional risk (Gaza)", "مخاطر إقليمية (غزة)"),
    "region_south": ("Regional risk (south)", "مخاطر إقليمية (الجنوب)"),
}


def _X(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "dti": df.dti, "years_history": df.years_history, "collateral_coverage": df.collateral_coverage,
        "prior_delinquencies": df.prior_delinquencies, "income_volatility": df.income_volatility,
        "sme": df.sme.astype(float), "region_gaza": (df.region == "gaza").astype(float),
        "region_south": (df.region == "south").astype(float),
    })[PD_FEATURES]


@dataclass
class CreditModels:
    scaler: StandardScaler
    pd_model: LogisticRegression
    lgd_model: LinearRegression
    auc: float
    gini: float


@lru_cache(maxsize=4)
def train(seed: int = 7) -> CreditModels:
    hist = synthetic.credit_history(seed=seed)
    X = _X(hist)
    scaler = StandardScaler().fit(X)
    split = int(len(hist) * 0.8)
    pd_model = LogisticRegression(max_iter=500).fit(scaler.transform(X[:split]), hist["default"][:split])
    auc = roc_auc_score(hist["default"][split:], pd_model.predict_proba(scaler.transform(X[split:]))[:, 1])
    pd_model = LogisticRegression(max_iter=500).fit(scaler.transform(X), hist["default"])
    lgd_X = _lgd_X(hist)
    y = np.log(hist.lgd / (1 - hist.lgd))
    lgd_model = LinearRegression().fit(lgd_X, y)
    return CreditModels(scaler, pd_model, lgd_model, float(auc), float(2 * auc - 1))


def _lgd_X(df: pd.DataFrame) -> np.ndarray:
    return np.column_stack([df.collateral_coverage, (df["product"] == "musharaka").astype(float),
                            (df["product"] == "ijara").astype(float)])


def score(apps: pd.DataFrame, seed: int = 7, top_reasons: int = 3) -> pd.DataFrame:
    m = train(seed)
    X = _X(apps)
    Z = m.scaler.transform(X)
    pd_ = m.pd_model.predict_proba(Z)[:, 1]
    lgd = 1 / (1 + np.exp(-m.lgd_model.predict(_lgd_X(apps))))
    contrib = Z * m.pd_model.coef_[0]  # >0 pushes PD up
    reasons = []
    for row in contrib:
        idx = np.argsort(-row)[:top_reasons]
        reasons.append([{"code": PD_FEATURES[i], "en": REASON_TEXT[PD_FEATURES[i]][0],
                         "ar": REASON_TEXT[PD_FEATURES[i]][1], "contribution": round(float(row[i]), 4)}
                        for i in idx if row[i] > 0])
    out = apps.copy()
    out["pd"] = np.round(pd_, 5)
    out["lgd"] = np.round(np.clip(lgd, 0.02, 0.98), 4)
    out["ead_factor"] = 1.0
    out["expected_loss_rate"] = np.round(out.pd * out.lgd, 6)
    out["reason_codes"] = reasons
    return out


def effective_return(apps: pd.DataFrame) -> np.ndarray:
    """Return rate r_i; Islamic products use profit-rate economics (BR-CPO-04).

    Murabaha: fixed mark-up (profit rate). Ijara: rental yield. Musharaka: expected venture return
    x bank profit-sharing ratio (B3.2).
    """
    r = apps.rate_or_profit_rate.to_numpy(dtype=float).copy()
    mush = (apps["product"] == "musharaka").to_numpy()
    r[mush] = (apps.expected_venture_return.to_numpy(dtype=float) * apps.profit_sharing_ratio.to_numpy(dtype=float))[mush]
    return r
