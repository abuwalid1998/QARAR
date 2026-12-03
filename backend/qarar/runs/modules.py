"""Module handlers: problem + scenario -> inputs -> compute -> explained results.

Each module exposes a form spec (so business users edit limits without code, BR-CORE-05), an
``inputs`` step (data snapshot, frozen before any model runs) and a ``compute`` step.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..data import synthetic as syn
from ..data.quality import DEFAULT_RULES, run_rules
from ..forecast import aml as f_aml
from ..forecast import credit as f_credit
from ..forecast import liquidity as f_liq
from ..forecast import supervision as f_sup
from ..optimize import m1_liquidity as m1
from ..optimize import m2_credit as m2
from ..optimize import m3_aml as m3
from ..optimize import m4_supervision as m4
from ..optimize.common import SolverPolicy
from ..scenarios.schema import MacroShock
from ..simulate import engines as sim


def F(key: str, en: str, ar: str, default: Any, group: str = "constraints", type_: str = "number", **kw: Any) -> dict:
    return {"key": key, "label_en": en, "label_ar": ar, "default": default, "group": group, "type": type_, **kw}


def K(key: str, en: str, ar: str, value: Any, unit: str = "", better: str | None = None) -> dict:
    v = round(float(value), 4) if isinstance(value, (int, float, np.floating, np.integer)) and not isinstance(value, bool) else value
    return {"key": key, "label_en": en, "label_ar": ar, "value": v, "unit": unit, "better": better}


FORM_SPECS: dict[str, list[dict]] = {
    "M1.buffer": [
        F("institution_id", "Participant", "المشارك", "BANK01", "parameters", "text"),
        F("alpha", "Max settlement-failure probability", "أقصى احتمال لفشل التسوية", 0.001, min=0.0001, max=0.1, step=0.0001),
        F("rule_based_buffer", "Current rule-based buffer (USD m)", "الاحتياطي الحالي القائم على القواعد (مليون دولار)", 25.0, "parameters", min=0),
        F("bucket_minutes", "Time bucket (minutes)", "الفترة الزمنية (دقيقة)", 60, "parameters", "select", options=[60, 30, 15]),
        F("horizon_days", "Horizon (business days)", "الأفق (أيام عمل)", 1, "parameters", min=1, max=5, step=1),
    ],
    "M1.system_heatmap": [
        F("n_participants", "Participants", "المشاركون", 25, "parameters", min=2, max=100, step=1),
        F("quantile", "Usage quantile (%)", "شريحة الاستخدام (%)", 95, "parameters", min=50, max=99.9, step=0.1),
        F("alpha", "Max acceptable breach probability", "أقصى احتمال تجاوز مقبول", 0.01, min=0.0001, max=0.2, step=0.001),
    ],
    "M1.schedule": [
        F("institution_id", "Participant", "المشارك", "BANK01", "parameters", "text"),
        F("n_payments", "Queued payments", "المدفوعات في قائمة الانتظار", 40, "parameters", min=5, max=50000, step=1),
        F("opening_balance", "Opening balance B0 (USD m)", "الرصيد الافتتاحي (مليون دولار)", 5.0, min=0),
        F("intraday_credit", "Intraday credit line (USD m)", "خط الائتمان خلال اليوم (مليون دولار)", 40.0, min=0),
        F("gamma", "Delay-cost weight γ", "وزن تكلفة التأخير γ", 0.01, "objective", min=0, max=1, step=0.001),
        F("bucket_minutes", "Time bucket (minutes)", "الفترة الزمنية (دقيقة)", 60, "parameters", "select", options=[60, 30, 15]),
    ],
    "M1.outage_reroute": [
        F("n_institutions", "Institutions", "المؤسسات", 10, "parameters", min=2, max=25, step=1),
        F("lambda_operational_cost", "Operational-cost weight λ", "وزن التكلفة التشغيلية λ", 0.2, "objective", min=0, max=10, step=0.05),
        F("allow_extra_capacity", "Allow buying extra capacity", "السماح بشراء سعة إضافية", True, type_="boolean"),
        F("critical_priority_unrouted", "Critical volume left unrouted", "حجم المدفوعات الحرجة غير الموجه", 0, min=0, max=0,
          readonly=True),
        F("extra_capacity_unit_cost", "Unit cost of extra capacity", "تكلفة وحدة السعة الإضافية", 20.0, "objective", min=0),
    ],
    "M1.intraday_credit": [
        F("n_participants", "Participants", "المشاركون", 25, "parameters", min=2, max=100, step=1),
        F("quantile", "Need quantile (%)", "شريحة الحاجة (%)", 99.5, "parameters", min=50, max=99.9, step=0.1),
        F("alpha", "Max acceptable breach probability", "أقصى احتمال تجاوز مقبول", 0.01, min=0.0001, max=0.2, step=0.001),
        F("system_cap", "System intraday credit cap (USD m)", "سقف الائتمان خلال اليوم للنظام (مليون دولار)", 60.0, min=0),
        F("participant_cap_multiple", "Per-participant cap (x own liquidity)", "سقف المشارك (× سيولته)", 1.0, min=0, max=5, step=0.1),
    ],
    "M2.allocation": [
        F("n_applications", "Applications in pipeline", "الطلبات قيد الدراسة", 300, "parameters", min=10, max=50000, step=10),
        F("budget", "Lending budget (USD m)", "ميزانية الإقراض (مليون دولار)", 60.0, min=0),
        F("el_max", "Expected-loss limit (USD m)", "حد الخسارة المتوقعة (مليون دولار)", 0.6, min=0, step=0.05),
        F("sector_cap", "Max share per sector", "الحد الأقصى لحصة القطاع", 0.20, min=0.01, max=1, step=0.01),
        F("region_cap", "Max share per region", "الحد الأقصى لحصة المنطقة", 0.45, min=0.05, max=1, step=0.01),
        F("single_obligor_limit", "Single-obligor limit (USD m)", "حد العميل الواحد (مليون دولار)", 4.0, min=0),
        F("rwa_max", "RWA limit (USD m)", "حد الأصول المرجحة بالمخاطر (مليون دولار)", 50.0, min=0),
        F("sme_min_share", "Minimum SME share", "الحد الأدنى لحصة المنشآت الصغيرة", 0.25, min=0, max=1, step=0.01),
        F("funding_cost", "Funding cost ρ", "تكلفة التمويل ρ", 0.045, "objective", min=0, max=0.3, step=0.001),
    ],
    "M3.triage": [
        F("n_alerts", "Open alerts", "التنبيهات المفتوحة", 300, "parameters", min=10, max=100000, step=10),
        F("n_analysts", "Analysts on shift", "المحللون المناوبون", 15, "parameters", min=1, max=300, step=1),
        F("capacity_multiplier", "Analyst-hours multiplier", "مضاعف ساعات المحللين", 1.0, min=0.1, max=10, step=0.1),
        F("horizon_hours", "Planning horizon (h)", "أفق التخطيط (ساعة)", 24, "parameters", min=1, max=168),
        F("group_linked_alerts", "Group linked alerts into cases", "تجميع التنبيهات المترابطة في حالات", True, "parameters", "boolean"),
    ],
    "M3.quality_backtest": [
        F("periods", "Periods to replay", "عدد الفترات المعاد تشغيلها", 8, "parameters", min=2, max=52, step=1),
        F("n_alerts", "Alerts per period", "التنبيهات لكل فترة", 200, "parameters", min=20, max=5000, step=10),
        F("n_analysts", "Analysts", "المحللون", 10, "parameters", min=1, max=300, step=1),
    ],
    "M4.schedule": [
        F("n_institutions", "Supervised institutions", "المؤسسات الخاضعة للرقابة", 60, "parameters", min=5, max=300, step=1),
        F("n_teams", "Inspection teams", "فرق التفتيش", 15, "parameters", min=1, max=60, step=1),
        F("discount", "Earliness reward δ (per month)", "مكافأة التبكير δ (شهريًا)", 0.04, "objective", min=0, max=0.5, step=0.01),
        F("min_risk_discretionary", "Min. risk score for discretionary inspection", "أدنى درجة مخاطر للتفتيش الاختياري", 35.0, min=0, max=100),
        F("mu", "Change penalty μ (re-plan)", "عقوبة التغيير μ (إعادة التخطيط)", 5.0, "objective", min=0),
    ],
    "STUDIO.credit_stress": [
        F("n_banks", "Banks", "البنوك", 25, "parameters", min=3, max=100, step=1),
        F("macro_shift", "Systematic factor shift (σ)", "إزاحة العامل النظامي (σ)", -1.0, "parameters", min=-5, max=2, step=0.1),
    ],
    "STUDIO.deposit_run": [F("n_banks", "Banks", "البنوك", 25, "parameters", min=3, max=100, step=1)],
    "STUDIO.contagion": [
        F("n_banks", "Banks", "البنوك", 25, "parameters", min=3, max=100, step=1),
        F("external_shock_pct", "External asset shock (%)", "صدمة الأصول الخارجية (%)", 0.0, "parameters", min=0, max=50),
    ],
    "STUDIO.reverse_stress": [
        F("n_banks", "Banks", "البنوك", 25, "parameters", min=3, max=100, step=1),
        F("threshold_pct_capital", "System P99 loss threshold (% of capital)", "عتبة خسارة P99 للنظام (% من رأس المال)", 50.0,
          "parameters", min=1, max=200),
    ],
}


def defaults(module: str) -> dict[str, Any]:
    return {f["key"]: f["default"] for f in FORM_SPECS.get(module, [])}


@dataclass
class Ctx:
    params: dict[str, Any]
    shocks: list[dict[str, Any]]
    seed: int
    paths: int
    policy: SolverPolicy
    shadow: bool = False
    impls: dict[str, str] = field(default_factory=dict)  # model_id -> implementation resolved from the registry

    @property
    def flow_model(self) -> str:
        return self.impls.get("m1.flow_forecast", "lgbm_quantile")

    def shock(self, kind: str) -> dict[str, Any] | None:
        return next((s for s in self.shocks if s["type"] == kind), None)


@dataclass
class ModuleHandler:
    inputs: Callable[[Ctx], dict[str, Any]]
    compute: Callable[[Ctx, dict[str, Any]], dict[str, Any]]
    dq_entity: str | None = None
    dq_frame: str | None = None


def _ok(errs: list[str]) -> dict[str, Any]:
    return {"passed": not errs, "errors": errs}


# ------------------------------------------------------------------------------------------------ M1
def _m1_buffer_inputs(c: Ctx) -> dict[str, Any]:
    return {"flow_history": syn.intraday_flow_history(seed=7)}


def _m1_buffer(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    p = c.params
    model = c.flow_model  # the validated production forecaster (the challenger in shadow runs)
    buckets = 1440 // int(p.get("bucket_minutes", 60))
    fc = f_liq.forecast_participant(p["institution_id"], seed=7, model=model, buckets=buckets,
                                    horizon_days=int(p.get("horizon_days", 1)))
    spike = c.shock("payment_spike")
    run = c.shock("deposit_run")
    vol = (spike or {}).get("volume_multiplier", 1.0)
    if run:
        vol *= 1 + np.mean(list(run["run_pct_by_segment"].values()) or [0]) / 100
    paths = f_liq.sample_ncp_paths(fc, c.paths, c.seed, volume_shock=vol)
    b = m1.minimum_buffer(paths, float(p["alpha"]))
    p50_ncp = np.cumsum(fc.inflow[0.5] - fc.outflow[0.5] * vol)
    bcbs = m1.bcbs248_indicators(p50_ncp, b["buffer"], fc.outflow[0.5] * vol, fc.inflow[0.5], float(fc.outflow[0.5][:10].sum()) * 0.1)
    rule = float(p["rule_based_buffer"])
    # back-test style check of the rule-based buffer on the same paths
    L = np.maximum(np.max(-paths, axis=1), 0)
    saving = rule - b["buffer"]
    daily = [{"date": fc.by_day[0]["date"], "buffer": b["buffer"], "p99_need": b["peak_need_percentiles"]["P99"]}]
    for i in range(1, len(fc.by_day)):  # BR-LPR-01: buffers for the following business days
        bi = m1.minimum_buffer(f_liq.sample_ncp_paths(fc.day(i), c.paths, c.seed + i, volume_shock=vol), float(p["alpha"]))
        daily.append({"date": fc.by_day[i]["date"], "buffer": bi["buffer"], "p99_need": bi["peak_need_percentiles"]["P99"]})
    return {
        "headline": {"en": f"Hold {b['buffer']:.2f}m: settlement-failure probability ≤ {p['alpha']:.2%}",
                     "ar": f"الاحتفاظ بـ {b['buffer']:.2f} مليون: احتمال فشل التسوية ≤ {p['alpha']:.2%}"},
        "kpis": [K("buffer", "Minimum buffer", "الحد الأدنى للاحتياطي", b["buffer"], "USD m", "lower"),
                 K("rule_buffer", "Rule-based buffer", "الاحتياطي القائم على القواعد", rule, "USD m"),
                 K("saving_pct", "Buffer change vs rule", "التغير مقارنة بالقاعدة", -100 * saving / rule if rule else 0, "%", "lower"),
                 K("rule_breach_prob", "Breach probability at rule buffer", "احتمال التجاوز عند احتياطي القاعدة",
                   float((L > rule).mean()), "prob", "lower"),
                 K("p99_need", "P99 peak liquidity need", "ذروة الحاجة للسيولة P99", b["peak_need_percentiles"]["P99"], "USD m")]
        + ([K("max_buffer_horizon", f"Largest buffer, next {len(daily)} business days", f"أكبر احتياطي خلال {len(daily)} أيام عمل",
              max(d["buffer"] for d in daily), "USD m")] if len(daily) > 1 else []),
        "results": {"buffer": b, "forecast": fc.to_dict(), "bcbs248": bcbs, "volume_shock": vol, "daily_buffers": daily,
                    "bucket_minutes": fc.bucket_minutes,
                    "ncp_fan": {q: np.round(np.percentile(paths, q, axis=0), 3).tolist() for q in (1, 5, 50, 95, 99)}},
        "binding_constraints": [{"family": "settlement-failure probability", "limit": p["alpha"],
                                 "detail": "Buffer is the (1-α) quantile of peak liquidity need"}],
        "invariants": _ok([] if b["breach_probability"] <= float(p["alpha"]) + 1e-12 else ["breach probability above α"]),
        "recommendation": {"title": f"Intraday buffer for {p['institution_id']}: {b['buffer']:.2f}m"},
    }


def _m1_heatmap(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    """BR-LPR-07 (Regulator Edition): system-wide intraday liquidity heat map across participants.

    Each participant's paths share one common factor, so a busy day is busy for everyone and the system
    view reflects correlated stress. Heat = quantile of intraday liquidity usage / available liquidity.
    """
    p = c.params
    n = int(p["n_participants"])
    q = float(p["quantile"])
    alpha = float(p["alpha"])
    usages, vol, paths_n = _participant_usage(c, n)
    avail = inp["available"].set_index("institution_id").available
    rows, sys_usage = [], None
    for iid, usage in usages.items():
        sys_usage = usage if sys_usage is None else sys_usage + usage
        uq = np.percentile(usage, q, axis=0)
        a = float(avail[iid])
        breach = float((usage.max(axis=1) > a).mean())
        rows.append({"institution_id": iid, "available": round(a, 3), "peak_usage_q": round(float(uq.max()), 3),
                     "peak_bucket": int(uq.argmax()), "breach_probability": round(breach, 5),
                     "heat": np.round(uq / a, 4).tolist(), "at_risk": breach > alpha})
    rows.sort(key=lambda r: -max(r["heat"]))
    sys_q = np.percentile(sys_usage, q, axis=0)
    at_risk = [r for r in rows if r["at_risk"]]
    peak_t = int(sys_q.argmax())
    return {
        "headline": {"en": f"{len(at_risk)} of {n} participants exceed their available intraday liquidity with probability above "
                           f"{alpha:.1%}; system usage peaks at {peak_t:02d}:00",
                     "ar": f"{len(at_risk)} من {n} مشاركًا يتجاوزون السيولة المتاحة خلال اليوم باحتمال يفوق {alpha:.1%}؛ "
                           f"ذروة استخدام النظام عند الساعة {peak_t:02d}:00"},
        "kpis": [K("at_risk", "Participants at risk", "مشاركون معرضون للخطر", len(at_risk), "", "lower"),
                 K("system_peak", f"System P{q:g} usage at peak", f"استخدام النظام P{q:g} عند الذروة", float(sys_q.max()), "USD m"),
                 K("system_available", "System available liquidity", "السيولة المتاحة للنظام", float(avail.iloc[:n].sum()), "USD m"),
                 K("peak_hour", "Peak hour", "ساعة الذروة", f"{peak_t:02d}:00", "")],
        "results": {"participants": rows, "system_usage_q": np.round(sys_q, 3).tolist(), "quantile": q, "paths": paths_n,
                    "volume_shock": vol},
        "binding_constraints": [], "invariants": _ok([]),
        "recommendation": {"title": f"System liquidity watch-list: {len(at_risk)} participants at risk"},
    }


def _participant_usage(c: Ctx, n: int) -> tuple[dict[str, np.ndarray], float, int]:
    """Intraday liquidity usage paths max(0, -NCP) per participant, sharing one common factor (correlated stress)."""
    paths_n = max(500, min(c.paths, 4000))
    vol = (c.shock("payment_spike") or {}).get("volume_multiplier", 1.0)
    common = np.random.default_rng(c.seed).standard_normal(paths_n)
    out = {}
    for i in range(n):
        iid = f"BANK{i + 1:02d}"
        fc = f_liq.forecast_participant(iid, seed=7, n_participants=n, model=c.flow_model)
        out[iid] = np.maximum(-f_liq.sample_ncp_paths(fc, paths_n, c.seed + 1000 + i, volume_shock=vol, common=common), 0.0)
    return out, vol, paths_n


def _m1_credit_inputs(c: Ctx) -> dict[str, Any]:
    from ..optimize.m1_credit import COLLATERAL

    base = _m1_heatmap_inputs(c)
    rng = syn.rng_for(7, "collateral")
    rows = []
    for r in base["available"].itertuples():
        for cls in COLLATERAL:
            rows.append((r.institution_id, cls, round(float(r.available * rng.uniform(0.0, 0.9)), 3)))
    return {**base, "holdings": pd.DataFrame(rows, columns=["institution_id", "collateral", "amount"])}


def _m1_credit(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    """BR-LPR-08: recommend central-bank intraday credit lines and collateral for participants at risk."""
    from ..optimize import m1_credit

    p = c.params
    n = int(p["n_participants"])
    q = float(p["quantile"])
    usages, vol, paths_n = _participant_usage(c, n)
    avail = inp["available"].set_index("institution_id").available
    need = {i: float(np.percentile(u.max(axis=1), q)) for i, u in usages.items()}
    tot_av = float(avail.iloc[:n].sum())
    part = pd.DataFrame({"institution_id": list(usages), "need": [need[i] for i in usages],
                         "available": [float(avail[i]) for i in usages],
                         "weight": [1.0 + float(avail[i]) / tot_av * n for i in usages]})
    pol = m1_credit.CreditPolicy(system_cap=float(p["system_cap"]), participant_cap_multiple=float(p["participant_cap_multiple"]))
    r = m1_credit.optimize(part, inp["holdings"], pol, c.policy)
    if "participants" not in r:
        return {"status": "infeasible", "headline": {"en": "No credit allocation satisfies the central bank's limits",
                                                     "ar": "لا يوجد توزيع ائتمان يحقق حدود البنك المركزي"},
                "kpis": [], "results": r, "binding_constraints": [], "invariants": _ok([])}
    lines = {x["institution_id"]: x["credit_line"] for x in r["participants"]}
    before = m1_credit.residual_breach(usages, {i: float(avail[i]) for i in usages}, {})
    after = m1_credit.residual_breach(usages, {i: float(avail[i]) for i in usages}, lines)
    hc = {k: v[0] for k, v in pol.collateral.items()}
    errs = []
    for x in r["participants"]:
        cover = sum((1 - hc[k]) * v for k, v in x["collateral"].items())
        x["breach_before"], x["breach_after"] = before[x["institution_id"]], after[x["institution_id"]]
        if x["credit_line"] > cover + 0.0005 * (1 + len(x["collateral"])):  # reported values are rounded to 0.001
            errs.append(f"{x['institution_id']} credit line exceeds haircut collateral")
    if r["total_credit"] > pol.system_cap + 1e-6:
        errs.append("system intraday credit cap exceeded")
    alpha = float(p["alpha"])
    risk_before = sum(1 for v in before.values() if v > alpha)
    risk_after = sum(1 for v in after.values() if v > alpha)
    n_lines = sum(1 for v in lines.values() if v > 1e-6)
    r["quantile"], r["paths"], r["volume_shock"] = q, paths_n, vol
    binding = ([{"family": "system intraday credit cap", "label_en": "System intraday credit cap",
                 "label_ar": "سقف الائتمان خلال اليوم للنظام", "dual": r["system_cap_dual"]}] if r["system_cap_binding"] else []) + \
              [{"family": "participant cap", "institution_id": x["institution_id"]} for x in r["participants"] if x["binding_participant_cap"]]
    return {
        "headline": {"en": f"Extend {r['total_credit']:.1f}m intraday credit to {n_lines} participants: those at risk fall from "
                           f"{risk_before} to {risk_after}; {r['uncovered']:.1f}m of need stays uncovered",
                     "ar": f"منح ائتمان خلال اليوم بقيمة {r['total_credit']:.1f} مليون لـ {n_lines} مشاركين: ينخفض عدد المعرضين للخطر من "
                           f"{risk_before} إلى {risk_after}؛ ويبقى {r['uncovered']:.1f} مليون من الحاجة غير مغطى"},
        "kpis": [K("total_credit", "Recommended intraday credit", "الائتمان خلال اليوم الموصى به", r["total_credit"], "USD m"),
                 K("at_risk_before", "Participants at risk before", "المعرضون للخطر قبل", risk_before, "", "lower"),
                 K("at_risk_after", "Participants at risk after", "المعرضون للخطر بعد", risk_after, "", "lower"),
                 K("uncovered", "Uncovered need", "الحاجة غير المغطاة", r["uncovered"], "USD m", "lower"),
                 K("cap_value", "Value of +1m system credit capacity", "قيمة +1 مليون من سقف الائتمان", r["system_cap_dual"], "")],
        "results": r, "binding_constraints": binding, "invariants": _ok(errs),
        "recommendation": {"title": f"Intraday credit plan: {r['total_credit']:.1f}m to {n_lines} participants"},
    }


def _m1_heatmap_inputs(c: Ctx) -> dict[str, Any]:
    n = int(c.params["n_participants"])
    hist = f_liq._history(7, n, 24)
    daily_out = hist.groupby("institution_id").outflow.sum() / hist.date.nunique()
    rng = syn.rng_for(7, "available")
    avail = (daily_out * 0.32 * rng.uniform(0.7, 1.5, len(daily_out))).round(3)
    return {"available": avail.rename("available").reset_index()}


def _m1_schedule_inputs(c: Ctx) -> dict[str, Any]:
    buckets = 1440 // int(c.params.get("bucket_minutes", 60))
    return {"payments": syn.queued_payments(int(c.params["n_payments"]), buckets=buckets, seed=c.seed % 10_000)}


def _m1_schedule(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    p = c.params
    fc = f_liq.forecast_participant(p["institution_id"], seed=7, buckets=1440 // int(p.get("bucket_minutes", 60)), model=c.flow_model)
    r = m1.schedule_payments(inp["payments"], fc.inflow[0.5], base_outflow=fc.outflow[0.5] * 0.5,
                             opening_balance=float(p["opening_balance"]), intraday_credit=float(p["intraday_credit"]),
                             gamma=float(p["gamma"]), policy=c.policy)
    if "peak_usage" not in r:
        return {"status": "infeasible", "headline": {"en": r.get("explanation", "Infeasible"), "ar": "لا يوجد جدول ممكن ضمن حد الائتمان"},
                "kpis": [], "results": r, "binding_constraints": [], "invariants": _ok([])}
    errs = [f"{s['payment_id']} outside window" for s in r["schedule"] if not s["earliest"] <= s["release_bucket"] <= s["deadline"]]
    return {
        "headline": {"en": f"Peak liquidity usage cut by {r['peak_reduction_pct']:.1f}% vs first-in-first-out",
                     "ar": f"خفض ذروة استخدام السيولة بنسبة {r['peak_reduction_pct']:.1f}% مقارنة بالأسبقية في الوصول"},
        "kpis": [K("peak", "Peak usage", "ذروة الاستخدام", r["peak_usage"], "USD m", "lower"),
                 K("fifo_peak", "FIFO peak usage", "ذروة الاستخدام (FIFO)", r["baseline_peak_usage_fifo"], "USD m"),
                 K("reduction", "Reduction", "الخفض", r["peak_reduction_pct"], "%", "higher"),
                 K("delayed", "Payments delayed", "المدفوعات المؤجلة", sum(1 for s in r["schedule"] if s["delayed_buckets"] > 0), "")],
        "results": r,
        "binding_constraints": ([{"family": "intraday credit limit", "limit": p["intraday_credit"]}] if r["credit_limit_binding"] else [])
        + [{"family": "peak usage", "buckets": r["peak_buckets"]}],
        "invariants": _ok(errs),
        "recommendation": {"title": f"Release schedule for {len(r['schedule'])} queued payments"},
    }


def _m1_reroute_inputs(c: Ctx) -> dict[str, Any]:
    seg = syn.demand_segments(int(c.params["n_institutions"]), seed=7)
    spike = c.shock("payment_spike")
    if spike:
        types = spike.get("payment_types") or list(m1.NATIVE)
        seg.loc[seg.payment_type.isin(types), "volume"] *= float(spike["volume_multiplier"])
    return {"segments": seg, "channels": syn.channels()}


def _m1_reroute(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    p = c.params
    o = c.shock("provider_outage") or {"channel_ids": ["IPS-X"], "start_hour": 0, "duration_hours": 48,
                                       "surviving_capacity_haircut": 1.0}
    hours = set(range(int(o["start_hour"]), min(48, int(o["start_hour"]) + int(o["duration_hours"]))))
    ri = m1.RerouteInputs(inp["segments"], inp["channels"], {ch: hours for ch in o["channel_ids"]},
                          lam=float(p["lambda_operational_cost"]), allow_extra_capacity=bool(p["allow_extra_capacity"]),
                          extra_capacity_unit_cost=float(p["extra_capacity_unit_cost"]),
                          capacity_haircut=float(o.get("surviving_capacity_haircut", 1.0)))
    r = m1.reroute(ri, c.policy)
    if "plan" not in r:
        return {"status": "infeasible", "headline": {"en": r.get("explanation", ""), "ar": "تعذر توجيه المدفوعات الحرجة بالسعة المتبقية"},
                "kpis": [], "results": r, "binding_constraints": [], "invariants": _ok([])}
    extra = m1.minimum_extra_capacity(ri, c.policy)
    seg = inp["segments"]
    avg_val = seg.drop_duplicates("payment_type").set_index("payment_type").avg_value_musd.to_dict()
    load_bt = r.pop("_load_by_type")
    unr_bt = r.pop("_unrouted_by_type")
    cap = {ch: np.array(v) for ch, v in r["channel_capacity"].items()}
    mc = sim.reroute_monte_carlo(load_bt, unr_bt, cap, avg_val, paths=c.paths, seed=c.seed)
    des = sim.payment_queue_des({ch: np.array(v) for ch, v in r["channel_load"].items()}, cap, seed=c.seed)
    crit_unrouted = r["unrouted"]["by_priority"].get("critical", {}).get("volume", 0.0)
    errs = [f"channel {ch} over capacity at hour {t}" for ch in cap for t, (l, k) in enumerate(zip(r["channel_load"][ch], cap[ch]))
            if l > k + 1e-3]
    if crit_unrouted > 1e-6:
        errs.append("critical-priority volume left unrouted")
    r["minimum_extra_capacity"] = extra
    r["monte_carlo"] = mc
    r["des_replay"] = des
    r["outage"] = {"channels": o["channel_ids"], "start_hour": o["start_hour"], "duration_hours": o["duration_hours"]}
    return {
        "headline": {"en": f"{100 * r['priority_volume_routable_share']:.1f}% of priority volume has a feasible reroute; "
                           f"{r['unrouted']['volume']:,.0f} transactions unroutable",
                     "ar": f"{100 * r['priority_volume_routable_share']:.1f}% من حجم المدفوعات ذات الأولوية لها مسار بديل ممكن؛ "
                           f"{r['unrouted']['volume']:,.0f} معاملة دون مسار"},
        "kpis": [K("disrupted_volume", "Disrupted volume", "الحجم المتأثر", r["disrupted"]["volume"], "txns"),
                 K("disrupted_value", "Disrupted value", "القيمة المتأثرة", r["disrupted"]["value_musd"], "USD m"),
                 K("priority_routable", "Priority volume rerouted", "المدفوعات ذات الأولوية المعاد توجيهها",
                   100 * r["priority_volume_routable_share"], "%", "higher"),
                 K("unrouted", "Unroutable volume", "الحجم غير القابل للتوجيه", r["unrouted"]["volume"], "txns", "lower"),
                 K("min_extra_capacity", "Min. extra capacity to clear all", "أدنى سعة إضافية لتصفية الكل",
                   extra.get("total_extra_capacity_per_hour", 0.0), "txns/h"),
                 K("mc_unrouted_p95", "Unroutable volume P95 (Monte Carlo)", "الحجم غير الموجه P95 (مونت كارلو)",
                   mc["unrouted_volume"]["P95"], "txns", "lower")],
        "results": r,
        "binding_constraints": r["binding_constraints"],
        "invariants": _ok(errs),
        "recommendation": {"title": f"Contingency reroute plan: outage of {', '.join(o['channel_ids'])} for {o['duration_hours']}h"},
    }


# ------------------------------------------------------------------------------------------------ M2
def _m2_inputs(c: Ctx) -> dict[str, Any]:
    n = int(c.params["n_applications"])
    apps = syn.loan_applications(n, max(20, n // 5), seed=7)
    return {"applications": apps, "exposures": syn.obligor_exposures(apps, seed=7)}


def _m2(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    p = c.params
    apps = f_credit.score(inp["applications"])
    sh = c.shock("pd_lgd_shift")
    if sh:
        apps["pd"] = np.clip(apps["pd"] * float(sh["pd_multiplier"]), 1e-5, 0.999)
        apps["lgd"] = np.clip(apps["lgd"] + float(sh["lgd_add"]), 0.01, 0.99)
    mac = c.shock("macro_shock")
    if mac:
        z = MacroShock(**mac).systematic_factor_shift()
        apps["pd"] = np.clip(sim.vasicek_conditional_pd(apps["pd"].to_numpy(), np.full(len(apps), 0.12), np.full(len(apps), z)), 1e-5, 0.999)
    lim = m2.CreditLimits(budget=float(p["budget"]), el_max=float(p["el_max"]), sector_cap=float(p["sector_cap"]),
                          region_cap=float(p["region_cap"]), single_obligor_limit=float(p["single_obligor_limit"]),
                          rwa_max=float(p["rwa_max"]), sme_min_share=float(p["sme_min_share"]),
                          funding_cost=float(p["funding_cost"]), locked=dict(p.get("locked", {})))
    r = m2.optimize(apps, lim, inp["exposures"], c.policy, frontier_points=6 if len(apps) <= 2000 else 0)
    if "summary" not in r:
        return {"status": "infeasible", "headline": {"en": r.get("explanation", ""), "ar": "لا يوجد توزيع يحقق جميع الحدود"},
                "kpis": [], "results": r, "binding_constraints": [], "invariants": _ok([])}
    s = r["summary"]
    errs = []
    if s["funded_amount"] > lim.budget + 1e-6:
        errs.append("budget exceeded")
    if s["expected_loss"] > lim.el_max + 1e-6:
        errs.append("expected-loss limit exceeded")
    if any(v > lim.sector_cap * s["funded_amount"] + 1e-6 for v in s["by_sector"].values()):
        errs.append("sector cap exceeded")
    return {
        "headline": {"en": f"Fund {s['funded_count']} loans ({s['funded_amount']:.1f}m): risk-adjusted return "
                           f"{s['expected_risk_adjusted_return']:.3f}m, {r.get('uplift_vs_baseline_pct', 0):+.1f}% vs deal-by-deal",
                     "ar": f"تمويل {s['funded_count']} قرضًا ({s['funded_amount']:.1f} مليون): عائد معدل بالمخاطر "
                           f"{s['expected_risk_adjusted_return']:.3f} مليون، {r.get('uplift_vs_baseline_pct', 0):+.1f}% مقارنة بقرار كل صفقة منفردة"},
        "kpis": [K("return", "Expected risk-adjusted return", "العائد المتوقع المعدل بالمخاطر", s["expected_risk_adjusted_return"], "USD m", "higher"),
                 K("uplift", "Uplift vs deal-by-deal", "التحسن مقارنة بقرار كل صفقة", r.get("uplift_vs_baseline_pct", 0), "%", "higher"),
                 K("funded", "Funded amount", "المبلغ الممول", s["funded_amount"], "USD m"),
                 K("el", "Expected loss", "الخسارة المتوقعة", s["expected_loss"], "USD m", "lower"),
                 K("sme_share", "SME share", "حصة المنشآت الصغيرة", 100 * s["sme_share"], "%"),
                 K("islamic_share", "Islamic products share", "حصة المنتجات الإسلامية",
                   100 * sum(v for k, v in s["by_product"].items() if k in syn.ISLAMIC) / s["funded_amount"] if s["funded_amount"] else 0, "%")],
        "results": r,
        "binding_constraints": r["binding_constraints"],
        "invariants": _ok(errs),
        "recommendation": {"title": f"Lending allocation: {s['funded_count']} loans, {s['funded_amount']:.1f}m"},
    }


# ------------------------------------------------------------------------------------------------ M3
def _m3_inputs(c: Ctx) -> dict[str, Any]:
    an = syn.analysts(int(c.params["n_analysts"]), seed=7)
    an["capacity_hours"] = an["capacity_hours"] * float(c.params["capacity_multiplier"])
    alerts = syn.aml_alerts(int(c.params["n_alerts"]), seed=c.seed % 10_000)
    return {"alerts": alerts, "analysts": an, "links": syn.transaction_links(alerts, seed=c.seed % 10_000)}


def _m3(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    al = f_aml.score(inp["alerts"])
    an = inp["analysts"]
    links = inp.get("links") if c.params.get("group_linked_alerts", True) else None
    r = m3.triage(al, an, horizon_h=float(c.params["horizon_hours"]), links=links, policy=c.policy, seed=c.seed % 1000)
    if "assignments" not in r:
        e = r["escalation"]
        if e.get("timed_out"):
            return {"status": "timed_out",
                    "headline": {"en": "No AML plan was found within the time limit. This does not mean none exists; "
                                       "run in batch mode or work the backlog in parts. No mandatory alert was dropped.",
                                 "ar": "لم يُعثر على خطة ضمن المهلة الزمنية، وهذا لا يعني عدم وجودها؛ شغّل بالنمط الدفعي أو "
                                       "قسّم المتأخرات. لم يتم إسقاط أي تنبيه إلزامي."},
                    "kpis": [], "results": r, "binding_constraints": [], "invariants": _ok([])}
        if e["shortfall_hours"] > 0:
            hl = {"en": f"Escalation: mandatory alerts need {e['mandatory_hours']}h but only {e['capacity_hours']}h "
                        f"available (shortfall {e['shortfall_hours']}h). No mandatory alert was dropped.",
                  "ar": f"تصعيد: التنبيهات الإلزامية تحتاج {e['mandatory_hours']} ساعة والمتاح {e['capacity_hours']} ساعة "
                        f"(عجز {e['shortfall_hours']} ساعة). لم يتم إسقاط أي تنبيه إلزامي."}
        elif e["mandatory_without_eligible_analyst"]:
            ids = ", ".join(e["mandatory_without_eligible_analyst"][:5])
            hl = {"en": f"Escalation: no analyst on shift has the skills, languages and independence for mandatory alert(s) {ids}. "
                        "No mandatory alert was dropped; assign a qualified analyst.",
                  "ar": f"تصعيد: لا يوجد محلل مناوب يملك المهارات واللغات والاستقلالية للتنبيهات الإلزامية {ids}. "
                        "لم يتم إسقاط أي تنبيه إلزامي؛ عيّن محللًا مؤهلًا."}
        else:
            hl = {"en": "Escalation: mandatory alerts cannot all be fitted into individual analysts' hours. No mandatory alert was dropped.",
                  "ar": "تصعيد: تعذر توزيع جميع التنبيهات الإلزامية على ساعات المحللين. لم يتم إسقاط أي تنبيه إلزامي."}
        return {"status": "infeasible", "headline": hl,
                "kpis": [K("shortfall", "Analyst-hour shortfall", "عجز ساعات المحللين", e["shortfall_hours"], "h")],
                "results": r, "binding_constraints": [], "invariants": _ok([])}
    errs = m3.check_invariants(r, al, an)
    return {
        "headline": {"en": f"Work {r['selected_count']} alerts today ({r['selected_mandatory']} mandatory): "
                           f"{r['uplift_expected_true_positives_pct']:+.0f}% expected true positives vs FIFO",
                     "ar": f"معالجة {r['selected_count']} تنبيهًا اليوم ({r['selected_mandatory']} إلزامية): "
                           f"{r['uplift_expected_true_positives_pct']:+.0f}% حالات مشبوهة متوقعة مقارنة بالأسبقية"},
        "kpis": [K("selected", "Alerts selected", "التنبيهات المختارة", r["selected_count"], ""),
                 K("mandatory", "Mandatory alerts covered", "التنبيهات الإلزامية المغطاة",
                   f"{r['selected_mandatory']}/{r['capacity']['mandatory_alerts']}", ""),
                 K("exp_tp", "Expected true positives", "الحالات المشبوهة المتوقعة", r["expected_true_positives"], "", "higher"),
                 K("uplift", "Uplift vs FIFO", "التحسن مقارنة بالأسبقية", r["uplift_expected_true_positives_pct"], "%", "higher"),
                 K("escalations", "SLA escalations", "تصعيدات اتفاقية مستوى الخدمة", len(r["sla_escalations"]), "", "lower"),
                 K("linked_cases", "Linked cases", "الحالات المترابطة", r["linked_cases"], "")],
        "results": r,
        "binding_constraints": r["binding_constraints"],
        "invariants": _ok(errs),
        "recommendation": {"title": f"AML work queue: {r['selected_count']} alerts across {len(an)} analysts"},
    }


def _m3_quality(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    from ..optimize import m3_quality

    p = c.params
    r = m3_quality.backtest(periods=int(p["periods"]), n_alerts=int(p["n_alerts"]), n_analysts=int(p["n_analysts"]),
                            seed=c.seed % 997 + 1)
    o, f = r["summary"]["optimizer"], r["summary"]["fifo"]
    up = r["summary"]["confirmed_coverage_uplift_pct"] or 0.0
    errs = [f"period {x['period']}: a mandatory alert was not worked" for x in r["periods"]
            if x.get("status") == "ok" and x["optimizer"]["mandatory_coverage"] < 1.0]
    return {
        "headline": {"en": f"Back-test over {p['periods']} periods: {100 * o['confirmed_coverage']:.0f}% of confirmed suspicious "
                           f"alerts worked in SLA vs {100 * f['confirmed_coverage']:.0f}% first-in-first-out ({up:+.0f}%; target +25%)",
                     "ar": f"اختبار رجعي على {p['periods']} فترات: عولجت {100 * o['confirmed_coverage']:.0f}% من التنبيهات المشبوهة المؤكدة "
                           f"ضمن المهلة مقابل {100 * f['confirmed_coverage']:.0f}% بالأسبقية ({up:+.0f}%؛ الهدف +25%)"},
        "kpis": [K("coverage_uplift", "Confirmed coverage uplift vs FIFO", "تحسن تغطية الحالات المؤكدة", up, "%", "higher"),
                 K("hit_rate", "Hit rate (optimizer)", "معدل الإصابة (المحسِّن)", 100 * o["hit_rate"], "%", "higher"),
                 K("hit_rate_fifo", "Hit rate (FIFO)", "معدل الإصابة (الأسبقية)", 100 * f["hit_rate"], "%"),
                 K("fp_rate", "False-positive rate (optimizer)", "معدل الإنذارات الكاذبة (المحسِّن)", 100 * o["false_positive_rate"], "%", "lower"),
                 K("sla_breaches", "SLA breaches (optimizer / FIFO)", "تجاوزات المهلة (المحسِّن / الأسبقية)",
                   f"{o['sla_breaches']} / {f['sla_breaches']}", "")],
        "results": r, "binding_constraints": [], "invariants": _ok(errs),
    }


# ------------------------------------------------------------------------------------------------ M4
def _m4_inputs(c: Ctx) -> dict[str, Any]:
    return {"institutions": syn.supervised_institutions(int(c.params["n_institutions"]), seed=7),
            "teams": syn.inspection_teams(int(c.params["n_teams"]), seed=7)}


def _m4(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    p = c.params
    ins = f_sup.score(inp["institutions"])
    prev = {k: tuple(v) for k, v in (p.get("previous_plan") or {}).items()}
    r = m4.plan(ins, inp["teams"], discount=float(p["discount"]), mu=float(p["mu"]), previous=prev or None,
                frozen_months=int(p.get("frozen_months", 0)), min_risk_discretionary=float(p["min_risk_discretionary"]),
                policy=c.policy, seed=c.seed % 1000)
    if "calendar" not in r:
        return {"status": "infeasible", "headline": {"en": r["explanation"]["reason"], "ar": "لا يمكن الوفاء بجميع دورات التفتيش الإلزامية"},
                "kpis": [], "results": r, "binding_constraints": [], "invariants": _ok([])}
    errs = m4.check_invariants(r, ins, inp["teams"])
    r["risk_scores"] = ins[["institution_id", "type", "risk_score", "composite_rating", "p_downgrade_12m"]
                          + [c_ for c_ in ins.columns if c_.startswith("rating_")]].to_dict(orient="records")
    full_util = [u for u in r["team_utilisation"] if u["used_days"] >= u["capacity_days"] * 0.95 and u["used_days"] > 0]
    return {
        "headline": {"en": f"{r['inspections']} inspections; {100 * r['top_quartile_share_of_days']:.0f}% of examiner days on the "
                           f"top-risk quartile; all {r['mandatory_due']} mandatory cycles met",
                     "ar": f"{r['inspections']} مهمة تفتيش؛ {100 * r['top_quartile_share_of_days']:.0f}% من أيام المفتشين للربع الأعلى مخاطرة؛ "
                           f"تم الوفاء بجميع الدورات الإلزامية ({r['mandatory_due']})"},
        "kpis": [K("inspections", "Inspections planned", "مهام التفتيش المخططة", r["inspections"], ""),
                 K("top_quartile", "Examiner days on top-risk quartile", "أيام المفتشين للربع الأعلى مخاطرة",
                   100 * r["top_quartile_share_of_days"], "%", "higher"),
                 K("baseline", "Fixed-cycle baseline", "خط الأساس (الدورة الثابتة)",
                   100 * r["fixed_cycle_baseline"]["top_quartile_share_of_days"], "%"),
                 K("mandatory_met", "Mandatory cycles met", "الدورات الإلزامية المنجزة", r["mandatory_met"], ""),
                 K("examiner_days", "Examiner days", "أيام المفتشين", r["examiner_days"], "days")],
        "results": r,
        "binding_constraints": [{"family": "team capacity", "team_id": u["team_id"], "month": u["month"]} for u in full_util[:25]],
        "invariants": _ok(errs),
        "recommendation": {"title": f"Risk-based inspection calendar: {r['inspections']} inspections over 12 months"},
    }


# -------------------------------------------------------------------------------------------- Studio
def _system_inputs(c: Ctx) -> dict[str, Any]:
    s = syn.banking_system(int(c.params["n_banks"]), seed=7)
    return {"banks": s.banks, "loan_book": s.loan_book, "deposit_segments": s.deposit_segments,
            "exposures": pd.DataFrame(s.exposures, columns=s.banks.institution_id, index=s.banks.institution_id)}


def _system(inp: dict[str, Any]) -> syn.BankingSystem:
    return syn.BankingSystem(inp["banks"], inp["exposures"].to_numpy(), inp["loan_book"], inp["deposit_segments"])


def _credit_stress_args(c: Ctx) -> dict[str, float]:
    shift = float(c.params.get("macro_shift", 0.0))
    mac = c.shock("macro_shock")
    if mac:
        shift = MacroShock(**mac).systematic_factor_shift()
    sh = c.shock("pd_lgd_shift") or {}
    return {"macro_shift": shift, "pd_multiplier": float(sh.get("pd_multiplier", 1.0)), "lgd_add": float(sh.get("lgd_add", 0.0))}


def _studio_credit(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    s = _system(inp)
    args = _credit_stress_args(c)
    r = sim.credit_loss_mc(s, paths=c.paths, seed=c.seed, **args)
    cap = float(s.banks.capital.sum())
    weak = [b for b in r["per_bank"] if b["p_capital_depletion"] > 0.01]
    return {
        "headline": {"en": f"System P99 credit loss {r['system']['P99']:.0f}m ({100 * r['system']['P99'] / cap:.1f}% of capital); "
                           f"{len(weak)} banks with >1% probability of capital depletion",
                     "ar": f"خسارة الائتمان للنظام عند P99 تبلغ {r['system']['P99']:.0f} مليون ({100 * r['system']['P99'] / cap:.1f}% من رأس المال)؛ "
                           f"{len(weak)} بنوك باحتمال استنزاف رأس المال >1%"},
        "kpis": [K("p50", "System loss P50", "خسارة النظام P50", r["system"]["P50"], "USD m"),
                 K("p95", "System loss P95", "خسارة النظام P95", r["system"]["P95"], "USD m"),
                 K("p99", "System loss P99", "خسارة النظام P99", r["system"]["P99"], "USD m", "lower"),
                 K("weak", "Banks at risk of capital depletion", "بنوك معرضة لاستنزاف رأس المال", len(weak), "", "lower")],
        "results": r | {"shock": args}, "binding_constraints": [], "invariants": _ok([]),
        "recommendation": {"title": "Macro-to-credit stress result"},
    }


def _studio_deposit(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    run = c.shock("deposit_run") or {"run_pct_by_segment": {"retail_less_stable": 15.0, "corporate": 20.0}, "horizon_days": 5}
    r = sim.deposit_run(_system(inp), run_pct_by_segment=run["run_pct_by_segment"], days=int(run["horizon_days"]),
                        paths=c.paths, seed=c.seed)
    return {
        "headline": {"en": f"{r['banks_with_shortfall_P99']} banks show an HQLA shortfall at P99 over {r['horizon_days']} days",
                     "ar": f"{r['banks_with_shortfall_P99']} بنوك تظهر عجزًا في الأصول السائلة عالية الجودة عند P99 خلال {r['horizon_days']} أيام"},
        "kpis": [K("banks_short", "Banks with P99 shortfall", "بنوك بعجز عند P99", r["banks_with_shortfall_P99"], "", "lower"),
                 K("max_gap", "Largest P99 liquidity gap", "أكبر فجوة سيولة P99", max(b["liquidity_gap_P99"] for b in r["per_bank"]), "USD m", "lower")],
        "results": r | {"shock": run}, "binding_constraints": [], "invariants": _ok([]),
        "recommendation": {"title": "Deposit-run stress result"},
    }


def _studio_contagion(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    fail = (c.shock("institution_failure") or {}).get("institution_ids", ["BANK01"])
    r = sim.contagion(_system(inp), failed=fail, external_shock_pct=float(c.params.get("external_shock_pct", 0.0)), seed=c.seed)
    return {
        "headline": {"en": f"Failure of {', '.join(fail)}: {r['defaults']} defaults, {len(r['affected'])} institutions affected, "
                           f"system DebtRank {r['system_debtrank']:.3f}",
                     "ar": f"تعثر {', '.join(fail)}: {r['defaults']} حالات تعثر، {len(r['affected'])} مؤسسات متأثرة، "
                           f"مؤشر DebtRank للنظام {r['system_debtrank']:.3f}"},
        "kpis": [K("defaults", "Defaults (Eisenberg-Noe)", "حالات التعثر (آيزنبرغ-نوي)", r["defaults"], "", "lower"),
                 K("affected", "Institutions affected", "المؤسسات المتأثرة", len(r["affected"]), "", "lower"),
                 K("debtrank", "System DebtRank", "مؤشر DebtRank للنظام", r["system_debtrank"], "", "lower"),
                 K("shortfall", "Interbank payment shortfall", "عجز المدفوعات بين البنوك", r["system_payment_shortfall"], "USD m", "lower")],
        "results": r | {"failed": fail}, "binding_constraints": [], "invariants": _ok([]),
        "recommendation": {"title": f"Contagion analysis: failure of {', '.join(fail)}"},
    }


def _studio_reverse(c: Ctx, inp: dict[str, Any]) -> dict[str, Any]:
    s = _system(inp)
    cap = float(s.banks.capital.sum())
    thr = float(c.params["threshold_pct_capital"]) / 100 * cap
    paths = min(c.paths, 4000)
    r = sim.reverse_stress(lambda k: sim.credit_loss_mc(s, paths=paths, seed=c.seed, macro_shift=-k)["system"]["P99"],
                           thr, 0.0, 6.0, tol=0.01)
    msg_en = (f"Smallest downturn breaking the threshold: systematic factor −{r['breaking_shock']:.2f}σ"
              if r["found"] else "No shock up to −6σ breaks the threshold")
    msg_ar = (f"أصغر ركود يتجاوز العتبة: العامل النظامي −{r['breaking_shock']:.2f}σ" if r["found"] else "لا توجد صدمة حتى −6σ تتجاوز العتبة")
    return {"headline": {"en": msg_en, "ar": msg_ar},
            "kpis": [K("shock", "Breaking shock (σ)", "الصدمة الحرجة (σ)", r["breaking_shock"] or 0, "σ"),
                     K("threshold", "Loss threshold", "عتبة الخسارة", thr, "USD m")],
            "results": r | {"threshold": thr}, "binding_constraints": [], "invariants": _ok([]),
            "recommendation": {"title": "Reverse stress test"}}


HANDLERS: dict[str, ModuleHandler] = {
    "M1.buffer": ModuleHandler(_m1_buffer_inputs, _m1_buffer),
    "M1.schedule": ModuleHandler(_m1_schedule_inputs, _m1_schedule),
    "M1.system_heatmap": ModuleHandler(_m1_heatmap_inputs, _m1_heatmap),
    "M1.intraday_credit": ModuleHandler(_m1_credit_inputs, _m1_credit),
    "M1.outage_reroute": ModuleHandler(_m1_reroute_inputs, _m1_reroute),
    "M2.allocation": ModuleHandler(_m2_inputs, _m2, "loan_application", "applications"),
    "M3.triage": ModuleHandler(_m3_inputs, _m3, "aml_alert", "alerts"),
    "M3.quality_backtest": ModuleHandler(lambda c: {}, _m3_quality),
    "M4.schedule": ModuleHandler(_m4_inputs, _m4, "prudential_indicator", "institutions"),
    "STUDIO.credit_stress": ModuleHandler(_system_inputs, _studio_credit),
    "STUDIO.deposit_run": ModuleHandler(_system_inputs, _studio_deposit),
    "STUDIO.contagion": ModuleHandler(_system_inputs, _studio_contagion),
    "STUDIO.reverse_stress": ModuleHandler(_system_inputs, _studio_reverse),
}


def data_quality(module: str, inputs: dict[str, Any]) -> dict[str, Any] | None:
    h = HANDLERS[module]
    if not h.dq_entity or not h.dq_frame:
        return None
    return run_rules(inputs[h.dq_frame], DEFAULT_RULES[h.dq_entity])
