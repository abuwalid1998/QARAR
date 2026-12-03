"""Model monitoring with alerts and automatic demotion (B8 "Monitor").

A monitoring cycle computes each production model's metrics against its amber/red thresholds, stores the reading
in the model's metric history, alerts validators on amber or red, and on red demotes the model to its fallback
(the most recent validated version of the same model) when one exists. The demoted version is ``suspended`` and
must be re-validated before it can return to production. Everything is audited.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core.config import get_settings
from ..core.db import AuditEvent, ModelVersion, Run
from ..core.util import utcnow

HISTORY = 90


def _rag(v: float, amber: float, red: float, higher_bad: bool = True) -> str:
    if higher_bad:
        return "red" if v > red else "amber" if v > amber else "green"
    return "red" if v < red else "amber" if v < amber else "green"


def _flow_forecast(s: Session) -> list[dict[str, Any]]:
    from ..forecast import liquidity as f_liq

    bt = f_liq.backtest_mape()
    wm = max(bt["inflow_wmape"], bt["outflow_wmape"])
    cov = min(bt["inflow_p90_coverage"], bt["outflow_p90_coverage"])
    return [{"metric": "Weighted MAPE (rolling)", "value": wm, "amber": 0.15, "red": 0.25, "status": _rag(wm, 0.15, 0.25)},
            {"metric": "P90 coverage", "value": cov, "amber": 0.85, "red": 0.80, "status": _rag(cov, 0.85, 0.80, False)}]


def _pd(s: Session) -> list[dict[str, Any]]:
    from ..forecast import credit as f_credit

    g = f_credit.train().gini
    base = 0.50  # Gini recorded at validation
    drop = (base - g) * 100
    return [{"metric": "Gini drop vs validation (points)", "value": round(drop, 2), "amber": 5, "red": 10, "status": _rag(drop, 5, 10)}]


def _aml(s: Session) -> list[dict[str, Any]]:
    from ..forecast import aml as f_aml

    auc = f_aml.train().auc
    base = 0.74
    rel = (auc - base) / base
    return [{"metric": "AUC vs validation (relative)", "value": round(rel, 4), "amber": -0.10, "red": -0.20,
             "status": _rag(rel, -0.10, -0.20, False)}]


def _optimizers(s: Session) -> list[dict[str, Any]]:
    finished = list(s.execute(select(Run).where(Run.status == "succeeded").order_by(Run.created_at.desc()).limit(200)).scalars())
    hits = sum(1 for r in finished if ((r.solver or {}).get("mip_gap") or 0) > 0.01)
    share = hits / len(finished) if finished else 0.0
    return [{"metric": "Runs ending with gap > 1%", "value": round(share, 4), "amber": 0.10, "red": 0.25, "status": _rag(share, 0.10, 0.25)}]


def _assistant(s: Session) -> list[dict[str, Any]]:
    ev = list(s.execute(select(AuditEvent).where(AuditEvent.action == "assistant.exchange")
                        .order_by(AuditEvent.seq.desc()).limit(500)).scalars())
    checked = [e for e in ev if (e.payload.get("verification") or {}).get("numbers_checked", 0) > 0]
    fails = sum(1 for e in checked if not e.payload["verification"].get("faithful", True))
    rate = fails / len(checked) if checked else 0.0
    return [{"metric": "Numeric-faithfulness failures caught", "value": round(rate, 4), "amber": 0.01, "red": 0.03,
             "status": _rag(rate, 0.01, 0.03)}]


CHECKS: dict[str, Callable[[Session], list[dict[str, Any]]]] = {
    "m1.flow_forecast": _flow_forecast,
    "m2.pd_scorecard": _pd,
    "m3.aml_classifier": _aml,
    "optimizers": _optimizers,
    "assistant.config": _assistant,
}


def fallback_for(s: Session, model_id: str, current: str) -> ModelVersion | None:
    rows = [r for r in s.execute(select(ModelVersion).where(ModelVersion.model_id == model_id,
                                                            ModelVersion.status == "validated")).scalars() if r.version != current]
    rows.sort(key=lambda r: r.updated_at or utcnow(), reverse=True)
    return rows[0] if rows else None


def run_cycle(s: Session, *, actor: str = "monitoring", checks: dict[str, Callable] | None = None) -> list[dict[str, Any]]:
    from ..notify import service as notify

    st = get_settings()
    out = []
    for model_id, fn in (checks or CHECKS).items():
        readings = fn(s)
        worst = "red" if any(r["status"] == "red" for r in readings) else "amber" if any(r["status"] == "amber" for r in readings) else "green"
        prod = s.execute(select(ModelVersion).where(ModelVersion.model_id == model_id,
                                                    ModelVersion.status == "production")).scalar_one_or_none()
        entry = {"model": model_id, "version": prod.version if prod else None, "status": worst, "readings": readings,
                 "at": utcnow().isoformat()}
        action = None
        if prod is not None:
            hist = list((prod.metrics or {}).get("history", []))[-(HISTORY - 1):] + [{"at": entry["at"], "status": worst, "readings": readings}]
            prod.metrics = {**(prod.metrics or {}), "latest": entry, "history": hist}
        if worst in ("amber", "red"):
            notify.notify(s, ["role:validator"], "threshold_breach",
                          f"Model monitoring {worst}: {model_id}" + (f"@{prod.version}" if prod else ""),
                          f"مراقبة النماذج ({'أحمر' if worst == 'red' else 'كهرماني'}): {model_id}", link="/models",
                          data={"model": model_id, "status": worst})
        if worst == "red" and prod is not None and st.auto_demote:
            fb = fallback_for(s, model_id, prod.version)
            if fb is not None:
                prod.status, prod.role = "suspended", "challenger"
                fb.status, fb.role, fb.updated_at = "production", "champion", utcnow()
                action = {"demoted": f"{model_id}@{prod.version}", "promoted_fallback": f"{model_id}@{fb.version}"}
                audit.record(s, actor, "model.auto_demoted", "model_version", f"{model_id}@{prod.version}",
                             {"readings": readings, "fallback": fb.version})
                notify.notify(s, ["role:validator", "role:admin"], "threshold_breach",
                              f"{model_id}@{prod.version} auto-demoted; fallback {fb.version} now in production",
                              f"تم خفض {model_id}@{prod.version} تلقائيًا؛ النسخة الاحتياطية {fb.version} في الإنتاج الآن", link="/models")
            else:
                action = {"demoted": None, "reason": "no validated fallback version; alert only"}
        entry["action"] = action
        out.append(entry)
    audit.record(s, actor, "monitoring.cycle", "model_registry", "all",
                 {"results": [{"model": e["model"], "status": e["status"], "action": e["action"]} for e in out]})
    return out
