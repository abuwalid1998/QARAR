"""Synthetic data generator (B4 "Synthetic data", risk R-1).

Produces statistically plausible, fully fictitious payments, liquidity flows, loan books, AML alerts
and prudential returns, so every module can be built, demoed and validated before production data
access is approved. All generators are pure functions of a seed: same seed, same data (NFR-T-10).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

SECTORS = [
    "trade", "manufacturing", "construction", "agriculture", "tourism", "health", "education", "ict",
    "transport", "real_estate", "energy", "food", "retail", "textiles", "pharma", "services", "telecom",
    "logistics", "finance", "crafts", "mining", "water", "automotive", "media", "hospitality", "fisheries",
    "furniture", "printing", "chemicals", "public_sector",
]
REGIONS = ["north", "centre", "south", "gaza", "jerusalem"]
PRODUCTS = ["term_loan", "murabaha", "ijara", "musharaka"]
ISLAMIC = {"murabaha", "ijara", "musharaka"}
CHANNEL_TYPES = ["RTGS", "ACH", "instant", "card", "wallet"]
PAYMENT_TYPES = ["rtgs_large", "ach_bulk", "instant_p2p", "card_pos", "wallet_p2m"]
PRIORITY_WEIGHT = {"critical": 1000.0, "high": 50.0, "normal": 5.0, "low": 1.0}
AML_SCENARIOS = {
    "SAN-01": ("sanctions", True), "PEP-02": ("pep", True), "REG-09": ("regulator_typology", True),
    "STR-11": ("cash", False), "WIR-21": ("wire", False), "TBML-31": ("trade", False),
    "VEL-41": ("cash", False), "XBR-51": ("wire", False), "MULE-61": ("wire", False),
}


def rng_for(seed: int, stream: str) -> np.random.Generator:
    """Independent, reproducible stream per dataset so adding one generator never shifts another."""
    return np.random.default_rng([seed, abs(hash_stream(stream))])


def hash_stream(s: str) -> int:
    h = 2166136261
    for ch in s.encode():
        h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
    return h


def institutions(n: int = 25, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "institutions")
    kinds = np.where(np.arange(n) < max(3, n // 8), "islamic_bank", "bank")
    size = np.sort(rng.lognormal(mean=0.0, sigma=0.8, size=n))[::-1]
    return pd.DataFrame({
        "institution_id": [f"BANK{i + 1:02d}" for i in range(n)],
        "name": [f"Bank {chr(65 + i % 26)}{'' if i < 26 else i // 26}" for i in range(n)],
        "type": kinds,
        "size_weight": size / size.sum(),
    })


# ----------------------------------------------------------------------------------------------- M1
def channels(seed: int = 7) -> pd.DataFrame:
    rows = [
        ("RTGS-1", "RTGS", "CB", 4_000, ["rtgs_large"]),
        ("ACH-1", "ACH", "CB", 60_000, ["ach_bulk"]),
        ("IPS-X", "instant", "Provider X", 45_000, ["instant_p2p", "wallet_p2m"]),
        ("IPS-Y", "instant", "Provider Y", 30_000, ["instant_p2p", "wallet_p2m"]),
        ("CARD-A", "card", "Switch A", 50_000, ["card_pos"]),
        ("CARD-B", "card", "Switch B", 25_000, ["card_pos"]),
        ("WAL-1", "wallet", "Wallet Co 1", 20_000, ["wallet_p2m", "instant_p2p"]),
        ("WAL-2", "wallet", "Wallet Co 2", 12_000, ["wallet_p2m"]),
        ("ACH-2", "ACH", "CB backup", 20_000, ["ach_bulk", "rtgs_large"]),
        ("RTGS-B", "RTGS", "CB contingency", 1_500, ["rtgs_large", "instant_p2p"]),
    ]
    return pd.DataFrame(rows, columns=["channel_id", "type", "operator", "capacity_per_hour", "eligible_types"])


def intraday_flow_history(n_participants: int = 5, days: int = 60, buckets: int = 24, seed: int = 7) -> pd.DataFrame:
    """Inflow/outflow history per participant with weekday, salary-day and intraday seasonality.

    ``buckets`` per day: 24 = hourly, 48 = 30-minute, 96 = 15-minute (BR-LPR-01). Finer buckets are noisier.
    """
    rng = rng_for(seed, "flows")
    start = date(2026, 1, 4)
    hours = np.arange(buckets) * 24.0 / buckets
    noise = 0.18 * np.sqrt(buckets / 24)
    shape_out = np.exp(-0.5 * ((hours - 10) / 2.5) ** 2) + 0.6 * np.exp(-0.5 * ((hours - 15) / 1.8) ** 2) + 0.05
    shape_in = np.exp(-0.5 * ((hours - 12) / 3.0) ** 2) + 0.5 * np.exp(-0.5 * ((hours - 16) / 2.0) ** 2) + 0.05
    rows = []
    for p in range(n_participants):
        scale = 40.0 * (1 + 0.6 * rng.random())  # USD millions per day
        for d in range(days):
            day = start + timedelta(days=d)
            dow = day.weekday()
            salary = 1.0 if day.day in (1, 2, 28, 29, 30) else 0.0
            level = scale * (1.0 + 0.25 * salary - 0.15 * (dow == 4)) * rng.lognormal(0, 0.08)
            out = level * shape_out / shape_out.sum() * rng.lognormal(0, noise, buckets)
            inn = level * shape_in / shape_in.sum() * rng.lognormal(0, noise, buckets)
            for b in range(buckets):
                rows.append((f"BANK{p + 1:02d}", day.isoformat(), b, dow, salary, float(inn[b]), float(out[b])))
    return pd.DataFrame(rows, columns=["institution_id", "date", "bucket", "dow", "salary_day", "inflow", "outflow"])


def queued_payments(n: int = 40, buckets: int = 24, seed: int = 7) -> pd.DataFrame:
    """Queued large payments with release windows. Windows are 2-10 hours long whatever the bucket size, and
    values are scaled so that a long queue still represents one realistic day of large-value traffic."""
    rng = rng_for(seed, "queued")
    f = buckets // 24  # buckets per hour
    e = rng.integers(0, buckets - 6 * f, n)
    window = rng.integers(2 * f, 10 * f, n)
    d = np.minimum(e + window, buckets - 1)
    pri = rng.choice(["critical", "high", "normal"], n, p=[0.15, 0.35, 0.5])
    scale = min(1.0, 40 / n)
    return pd.DataFrame({
        "payment_id": [f"PAY{i:05d}" for i in range(n)],
        "value": np.round(rng.lognormal(0.3, 0.9, n) * scale, 4),  # USD millions
        "earliest": e, "deadline": d, "priority": pri,
    })


def demand_segments(n_inst: int = 10, horizon_h: int = 48, seed: int = 7) -> pd.DataFrame:
    """Forecast transaction volume D(k,t) per segment k = institution x payment type x priority."""
    rng = rng_for(seed, "segments")
    insts = institutions(n_inst, seed)
    t = np.arange(horizon_h)
    hod = t % 24
    profile = 0.15 + np.exp(-0.5 * ((hod - 11) / 3.5) ** 2) + 0.5 * np.exp(-0.5 * ((hod - 17) / 2.5) ** 2)
    base_type = {"rtgs_large": 120, "ach_bulk": 2500, "instant_p2p": 2400, "card_pos": 2800, "wallet_p2m": 1100}
    pri_mix = {"rtgs_large": {"critical": 0.6, "high": 0.4}, "ach_bulk": {"high": 0.3, "normal": 0.7},
               "instant_p2p": {"high": 0.25, "normal": 0.55, "low": 0.2}, "card_pos": {"normal": 0.7, "low": 0.3},
               "wallet_p2m": {"normal": 0.5, "low": 0.5}}
    rows = []
    for _, inst in insts.iterrows():
        w = inst.size_weight * len(insts)
        for ptype, base in base_type.items():
            for pri, share in pri_mix[ptype].items():
                vol = base * w * share * profile / profile.mean() * rng.lognormal(0, 0.1, horizon_h)
                avg_value = {"rtgs_large": 0.8, "ach_bulk": 0.004, "instant_p2p": 0.0006, "card_pos": 0.00008,
                             "wallet_p2m": 0.00005}[ptype]
                for h in t:
                    rows.append((f"{inst.institution_id}|{ptype}|{pri}", inst.institution_id, ptype, pri, int(h),
                                 float(vol[h]), avg_value))
    return pd.DataFrame(rows, columns=["segment", "institution_id", "payment_type", "priority", "t", "volume",
                                       "avg_value_musd"])


# ----------------------------------------------------------------------------------------------- M2
def _credit_features(rng: np.random.Generator, n: int) -> pd.DataFrame:
    product = rng.choice(PRODUCTS, n, p=[0.45, 0.3, 0.15, 0.1])
    return pd.DataFrame({
        "sector": rng.choice(SECTORS, n),
        "region": rng.choice(REGIONS, n, p=[0.28, 0.3, 0.22, 0.1, 0.1]),
        "product": product,
        "sme": rng.random(n) < 0.45,
        "dti": np.clip(rng.beta(2.2, 4.0, n), 0.02, 0.95),
        "years_history": np.round(rng.gamma(2.0, 3.0, n), 1),
        "collateral_coverage": np.clip(rng.normal(0.9, 0.45, n), 0.0, 2.5),
        "prior_delinquencies": rng.poisson(0.35, n),
        "income_volatility": np.clip(rng.gamma(2.0, 0.08, n), 0.01, 1.2),
    })


def _true_pd(df: pd.DataFrame) -> np.ndarray:
    z = (-3.4 + 3.2 * df.dti - 0.08 * df.years_history - 0.7 * df.collateral_coverage + 0.55 * df.prior_delinquencies
         + 1.6 * df.income_volatility + 0.25 * df.sme.astype(float)
         + df.region.map({"gaza": 0.6, "south": 0.15}).fillna(0.0))
    return 1 / (1 + np.exp(-z))


def credit_history(n: int = 6000, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "credit_hist")
    df = _credit_features(rng, n)
    df["default"] = (rng.random(n) < _true_pd(df)).astype(int)
    lgd_mean = np.clip(0.65 - 0.3 * df.collateral_coverage + 0.1 * (df["product"] == "musharaka"), 0.05, 0.95)
    df["lgd"] = np.clip(rng.beta(lgd_mean * 8, (1 - lgd_mean) * 8), 0.01, 0.99)
    return df


def loan_applications(n: int = 300, n_obligor_groups: int = 60, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "applications")
    df = _credit_features(rng, n)
    amax = np.round(rng.lognormal(-0.4, 0.9, n), 3)  # USD millions
    df.insert(0, "application_id", [f"APP{i:05d}" for i in range(n)])
    df.insert(1, "customer_id", [f"CUS{rng.integers(1e6):06d}" for _ in range(n)])
    df["obligor_group"] = [f"GRP{g:03d}" for g in rng.integers(0, n_obligor_groups, n)]
    df["amount_max"] = amax
    df["amount_min"] = np.round(amax * rng.uniform(0.4, 0.9, n), 3)
    df["tenor_months"] = rng.choice([12, 24, 36, 60, 84], n)
    base = np.where(df["product"] == "term_loan", 0.085, 0.078)
    df["rate_or_profit_rate"] = np.round(base + 0.06 * df.dti + rng.normal(0, 0.006, n), 4)
    # Musharaka: expected profit share of the venture x bank's profit-sharing ratio (B3.2)
    df["expected_venture_return"] = np.where(df["product"] == "musharaka", rng.uniform(0.12, 0.24, n), np.nan)
    df["profit_sharing_ratio"] = np.where(df["product"] == "musharaka", rng.uniform(0.4, 0.7, n), np.nan)
    df["risk_weight"] = np.where(df.sme, 0.75, 1.0) * np.where(df.collateral_coverage > 1.2, 0.8, 1.0)
    return df


def obligor_exposures(apps: pd.DataFrame, seed: int = 7) -> dict[str, float]:
    rng = rng_for(seed, "exposures")
    return {g: float(np.round(rng.uniform(0, 1.5), 3)) for g in sorted(apps.obligor_group.unique())}


# ----------------------------------------------------------------------------------------------- M3
def _alert_frame(rng: np.random.Generator, n: int) -> pd.DataFrame:
    codes = list(AML_SCENARIOS)
    p = np.array([0.008, 0.016, 0.008, 0.22, 0.2, 0.08, 0.2, 0.15, 0.11])
    scen = rng.choice(codes, n, p=p / p.sum())
    df = pd.DataFrame({
        "scenario_code": scen,
        "amount_zscore": np.round(rng.gamma(2.0, 1.1, n), 2),
        "customer_risk": rng.choice([1, 2, 3, 4], n, p=[0.45, 0.3, 0.18, 0.07]),
        "cross_border_share": np.round(rng.beta(1.2, 4, n), 3),
        "txn_velocity": np.round(rng.gamma(2.0, 2.0, n), 2),
        "network_degree": rng.poisson(3, n),
        "hops_to_known_bad": rng.choice([1, 2, 3, 4, 9], n, p=[0.04, 0.1, 0.2, 0.26, 0.4]),
        "prior_alerts_90d": rng.poisson(0.8, n),
        "language": rng.choice(["ar", "en"], n, p=[0.75, 0.25]),
    })
    df["skill"] = df.scenario_code.map(lambda c: AML_SCENARIOS[c][0])
    df["mandatory_flag"] = df.scenario_code.map(lambda c: AML_SCENARIOS[c][1])
    return df


def _aml_truth(df: pd.DataFrame) -> np.ndarray:
    z = (-3.6 + 0.35 * df.amount_zscore + 0.55 * df.customer_risk + 2.2 * df.cross_border_share
         + 0.08 * df.txn_velocity + 0.12 * df.network_degree - 0.45 * np.minimum(df.hops_to_known_bad, 5)
         + 0.25 * df.prior_alerts_90d + df.scenario_code.map({"TBML-31": 0.6, "MULE-61": 0.8}).fillna(0.0))
    return 1 / (1 + np.exp(-z))


def aml_history(n: int = 8000, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "aml_hist")
    df = _alert_frame(rng, n)
    df["suspicious"] = (rng.random(n) < _aml_truth(df)).astype(int)
    return df


def aml_alerts(n: int = 300, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "aml_alerts")
    df = _alert_frame(rng, n)
    df.insert(0, "alert_id", [f"ALR{i:06d}" for i in range(n)])
    df.insert(1, "customer_id", [f"CUS{rng.integers(1e4):04d}" for _ in range(n)])
    df["age_hours"] = np.round(rng.uniform(0, 96, n), 1)
    df["sla_hours_left"] = np.round(np.where(df.mandatory_flag, rng.uniform(2, 48, n), rng.uniform(4, 240, n)), 1)
    df["effort_hours"] = np.round(np.clip(rng.gamma(2.0, 0.8, n) + 0.5 * df.mandatory_flag, 0.5, 12), 1)
    df["severity_value"] = np.round(1 + df.amount_zscore * df.customer_risk / 2, 2)
    return df


def transaction_links(alerts: pd.DataFrame, seed: int = 7, ring_share: float = 0.12) -> pd.DataFrame:
    """Customer-to-customer transaction links among alerted customers (graph features, BR-AML-06).

    Mule-type alerts are wired into small rings of 2-4 customers, plus a few random counterparties, so a
    realistic share of alerts belongs to a linked case.
    """
    rng = rng_for(seed, "links")
    custs = alerts.customer_id.drop_duplicates().tolist()
    mule = alerts[alerts.scenario_code.isin(["MULE-61", "WIR-21", "XBR-51"])].customer_id.drop_duplicates().tolist()
    rng.shuffle(mule)
    rows = []
    i = 0
    while i < len(mule) * ring_share * 3:
        size = int(rng.integers(2, 5))
        ring = mule[i:i + size]
        rows += [(a, b) for a, b in zip(ring, ring[1:])]
        i += size
    for _ in range(int(len(custs) * 0.03)):
        a, b = rng.choice(custs, 2, replace=False)
        rows.append((a, b))
    return pd.DataFrame(rows, columns=["customer_a", "customer_b"]).drop_duplicates()


def analysts(n: int = 15, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "analysts")
    all_skills = ["sanctions", "pep", "regulator_typology", "cash", "wire", "trade"]
    rows = []
    for i in range(n):
        k = rng.integers(2, 5)
        skills = set(rng.choice(all_skills, k, replace=False).tolist())
        if i < 3:
            skills |= {"sanctions", "pep", "regulator_typology"}
        langs = ["ar", "en"] if rng.random() < 0.6 else ["ar"]
        conflicts = [f"CUS{rng.integers(1e4):04d}" for _ in range(rng.integers(0, 3))]
        rows.append((f"AN{i + 1:03d}", sorted(skills), langs, float(rng.choice([6.0, 7.0, 7.5])), conflicts))
    return pd.DataFrame(rows, columns=["analyst_id", "skills", "languages", "capacity_hours", "conflicts"])


# ----------------------------------------------------------------------------------------------- M4
INDICATORS = ["car", "npl_ratio", "lcr", "roa", "cost_income", "mgmt_score", "fx_gap", "it_cyber_score"]


def supervised_institutions(n: int = 60, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "supervised")
    kind = rng.choice(["bank", "islamic_bank", "mfi", "psp"], n, p=[0.3, 0.15, 0.3, 0.25])
    df = pd.DataFrame({
        "institution_id": [f"INS{i + 1:03d}" for i in range(n)],
        "type": kind,
        "car": np.round(np.clip(rng.normal(0.16, 0.04, n), 0.06, 0.35), 4),
        "npl_ratio": np.round(np.clip(rng.gamma(2.0, 0.025, n), 0.005, 0.35), 4),
        "lcr": np.round(np.clip(rng.normal(1.6, 0.5, n), 0.6, 3.5), 3),
        "roa": np.round(rng.normal(0.011, 0.008, n), 4),
        "cost_income": np.round(np.clip(rng.normal(0.58, 0.12, n), 0.3, 1.1), 3),
        "mgmt_score": rng.choice([1, 2, 3, 4, 5], n, p=[0.15, 0.35, 0.3, 0.15, 0.05]),
        "fx_gap": np.round(np.abs(rng.normal(0.08, 0.07, n)), 3),
        "it_cyber_score": rng.choice([1, 2, 3, 4, 5], n, p=[0.1, 0.3, 0.3, 0.2, 0.1]),
        "months_since_inspection": rng.integers(1, 40, n),
    })
    df["cycle_months"] = df.type.map({"bank": 24, "islamic_bank": 24, "mfi": 36, "psp": 36})
    df["exam_days"] = df.type.map({"bank": 60, "islamic_bank": 60, "mfi": 30, "psp": 25}) + rng.integers(-5, 6, n)
    df["required_skills"] = [
        sorted({"islamic"} if t == "islamic_bank" else set()) + (["it_cyber"] if it >= 4 else [])
        for t, it in zip(df.type, df.it_cyber_score)
    ]
    return df


def inspection_teams(n: int = 15, seed: int = 7) -> pd.DataFrame:
    rng = rng_for(seed, "teams")
    rows = []
    for i in range(n):
        skills = []
        if rng.random() < 0.4:
            skills.append("islamic")
        if rng.random() < 0.35:
            skills.append("it_cyber")
        examiners = int(rng.integers(3, 6))
        rows.append((f"TEAM{i + 1:02d}", skills, examiners, examiners * 5))  # on-site examiner-days per month (~25% of time; rest is off-site)
    rows[0] = ("TEAM01", ["islamic", "it_cyber"], rows[0][2], rows[0][3])
    return pd.DataFrame(rows, columns=["team_id", "skills", "examiners", "days_per_month"])


# ---------------------------------------------------------------------------------------- Studio
@dataclass
class BankingSystem:
    banks: pd.DataFrame          # institution_id, capital, external_assets, deposits, hqla
    exposures: np.ndarray        # L[i, j] = amount bank i owes bank j
    loan_book: pd.DataFrame      # institution_id, segment, ead, pd, lgd, rho
    deposit_segments: pd.DataFrame


def banking_system(n: int = 25, seed: int = 7) -> BankingSystem:
    rng = rng_for(seed, "system")
    inst = institutions(n, seed)
    size = inst.size_weight.to_numpy() * 10_000  # USD millions total assets
    capital = size * rng.uniform(0.09, 0.16, n)
    L = np.zeros((n, n))
    for i in range(n):
        k = rng.integers(2, 6)
        cps = rng.choice([j for j in range(n) if j != i], k, replace=False)
        for j in cps:
            L[i, j] = size[i] * rng.uniform(0.01, 0.05)
    banks = pd.DataFrame({
        "institution_id": inst.institution_id, "capital": capital, "external_assets": size * 0.85,
        "deposits": size * 0.72, "hqla": size * rng.uniform(0.12, 0.25, n),
    })
    segs = []
    for i, iid in enumerate(inst.institution_id):
        for seg, share, pd_, lgd, rho in [("retail", 0.35, 0.025, 0.45, 0.08), ("sme", 0.3, 0.045, 0.5, 0.12),
                                          ("corporate", 0.25, 0.02, 0.4, 0.18), ("public", 0.1, 0.03, 0.3, 0.2)]:
            segs.append((iid, seg, size[i] * 0.6 * share, pd_ * rng.uniform(0.7, 1.4), lgd, rho))
    loan_book = pd.DataFrame(segs, columns=["institution_id", "segment", "ead", "pd", "lgd", "rho"])
    deps = []
    for i, iid in enumerate(inst.institution_id):
        for seg, share, mu, sd in [("retail_stable", 0.45, 0.01, 0.005), ("retail_less_stable", 0.25, 0.04, 0.02),
                                   ("corporate", 0.2, 0.08, 0.04), ("government", 0.1, 0.05, 0.05)]:
            deps.append((iid, seg, size[i] * 0.72 * share, mu, sd))
    deposit_segments = pd.DataFrame(deps, columns=["institution_id", "segment", "balance", "base_outflow",
                                                   "outflow_sd"])
    return BankingSystem(banks, L, loan_book, deposit_segments)


def describe() -> dict[str, Any]:
    return {
        "datasets": ["institutions", "channels", "intraday_flow_history", "queued_payments", "demand_segments",
                     "credit_history", "loan_applications", "aml_history", "aml_alerts", "analysts",
                     "supervised_institutions", "inspection_teams", "banking_system"],
        "note": "All data is synthetic and fictitious. Same seed -> identical data.",
    }
