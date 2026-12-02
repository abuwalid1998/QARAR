"""TS-04 dq-svc: data-quality rules (BR-CORE-03).

Rules cover completeness, validity, uniqueness, timeliness and reconciliation to control totals.
A failed *critical* rule quarantines the batch and blocks any model run that would use it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd


@dataclass
class Rule:
    id: str
    kind: str  # completeness | validity | uniqueness | reconciliation | timeliness
    column: str | None
    critical: bool = True
    params: dict[str, Any] = field(default_factory=dict)


def _check(df: pd.DataFrame, r: Rule) -> tuple[bool, str, int]:
    if r.column and r.column not in df.columns:
        return False, f"column '{r.column}' missing", len(df)
    if r.kind == "completeness":
        bad = int(df[r.column].isna().sum())
        max_null = r.params.get("max_null_ratio", 0.0)
        return bad <= max_null * len(df), f"{bad} null values", bad
    if r.kind == "validity":
        col = pd.to_numeric(df[r.column], errors="coerce") if "min" in r.params or "max" in r.params else df[r.column]
        mask = pd.Series(True, index=df.index)
        if "min" in r.params:
            mask &= col >= r.params["min"]
        if "max" in r.params:
            mask &= col <= r.params["max"]
        if "allowed" in r.params:
            mask &= df[r.column].isin(r.params["allowed"])
        bad = int((~mask).sum())
        return bad == 0, f"{bad} invalid values", bad
    if r.kind == "uniqueness":
        bad = int(df[r.column].duplicated().sum())
        return bad == 0, f"{bad} duplicate keys", bad
    if r.kind == "reconciliation":
        total = float(pd.to_numeric(df[r.column], errors="coerce").sum())
        expected = float(r.params["control_total"])
        tol = float(r.params.get("tolerance", 0.005))
        ok = abs(total - expected) <= tol * max(abs(expected), 1e-9)
        return ok, f"sum={total:.4f} vs control={expected:.4f}", 0 if ok else 1
    if r.kind == "timeliness":
        ts = pd.to_datetime(df[r.column], errors="coerce", utc=True)
        lag_h = (pd.Timestamp.now(tz="UTC") - ts.max()).total_seconds() / 3600 if ts.notna().any() else 1e9
        return lag_h <= r.params.get("max_lag_hours", 36), f"latest record {lag_h:.1f}h old", 0
    raise ValueError(f"unknown rule kind {r.kind}")


def run_rules(df: pd.DataFrame, rules: list[Rule]) -> dict[str, Any]:
    results = []
    for r in rules:
        ok, msg, bad = _check(df, r)
        results.append({"rule": r.id, "kind": r.kind, "column": r.column, "critical": r.critical, "passed": ok,
                        "detail": msg, "failed_rows": bad})
    critical_failed = [x["rule"] for x in results if x["critical"] and not x["passed"]]
    return {"rows": len(df), "passed": not critical_failed, "critical_failures": critical_failed,
            "warnings": [x["rule"] for x in results if not x["critical"] and not x["passed"]], "results": results}


# Default rule-sets per canonical entity -------------------------------------------------------------
DEFAULT_RULES: dict[str, list[Rule]] = {
    "payment": [
        Rule("PAY-C1", "completeness", "payment_id"), Rule("PAY-U1", "uniqueness", "payment_id"),
        Rule("PAY-V1", "validity", "amount", params={"min": 0}),
        Rule("PAY-V2", "validity", "priority", params={"allowed": ["critical", "high", "normal", "low"]}),
        Rule("PAY-C2", "completeness", "channel_id", critical=False, params={"max_null_ratio": 0.01}),
    ],
    "loan_application": [
        Rule("APP-C1", "completeness", "application_id"), Rule("APP-U1", "uniqueness", "application_id"),
        Rule("APP-V1", "validity", "amount_max", params={"min": 0}),
        Rule("APP-V2", "validity", "product", params={"allowed": ["term_loan", "murabaha", "ijara", "musharaka"]}),
    ],
    "aml_alert": [
        Rule("ALR-C1", "completeness", "alert_id"), Rule("ALR-U1", "uniqueness", "alert_id"),
        Rule("ALR-V1", "validity", "effort_hours", params={"min": 0, "max": 80}),
        Rule("ALR-C2", "completeness", "mandatory_flag"),
    ],
    "prudential_indicator": [
        Rule("PRU-C1", "completeness", "institution_id"),
        Rule("PRU-V1", "validity", "car", params={"min": -1, "max": 5}),
        Rule("PRU-V2", "validity", "npl_ratio", params={"min": 0, "max": 1}),
    ],
}
