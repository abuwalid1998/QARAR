"""Model registry and validation workflow (B8, GOV-04).

Forecasting models, optimization formulations, simulation engines and the Assistant configuration
are all *models*: inventoried, validated, versioned and monitored. Only the validator role can
promote; only production versions run for recommendations; challengers run in shadow.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core.db import ModelVersion
from ..core.errors import conflict, forbidden, not_found
from ..core.security import Principal, Role
from ..core.util import utcnow

# module -> models that must have a production version before the module may run
MODULE_MODELS: dict[str, list[str]] = {
    "M1.buffer": ["m1.flow_forecast", "m1.buffer_mc"],
    "M1.schedule": ["m1.flow_forecast", "m1.release_milp"],
    "M1.outage_reroute": ["m1.reroute_lp", "studio.payment_des"],
    "M1.system_heatmap": ["m1.flow_forecast", "m1.buffer_mc"],
    "M1.intraday_credit": ["m1.flow_forecast", "m1.buffer_mc", "m1.credit_lp"],
    "M2.allocation": ["m2.pd_scorecard", "m2.lgd_model", "m2.allocation_milp"],
    "M3.triage": ["m3.aml_classifier", "m3.triage_cpsat"],
    "M3.quality_backtest": ["m3.aml_classifier", "m3.triage_cpsat"],
    "M4.schedule": ["m4.risk_score", "m4.schedule_cpsat"],
    "STUDIO.credit_stress": ["studio.vasicek_mc"],
    "STUDIO.deposit_run": ["studio.deposit_run_mc"],
    "STUDIO.contagion": ["studio.eisenberg_noe"],
    "STUDIO.reverse_stress": ["studio.vasicek_mc"],
}

SEED: list[dict[str, Any]] = [
    # model_id, version, module, kind, name, status, role, card
    dict(model_id="m1.flow_forecast", version="1.0.0", module="M1", kind="forecast", status="production",
         name="Intraday flow forecaster - LightGBM quantile (P10/P50/P90)",
         card={"impl": "lgbm_quantile", "method": "LightGBM quantile regression",
               "features": ["bucket", "dow", "salary_day", "lag_day", "lag_week"],
               "limitations": "Trained on synthetic history until pilot data is approved."}),
    dict(model_id="m1.flow_forecast", version="0.9.0", module="M1", kind="forecast", status="validated",
         role="challenger", name="Intraday flow forecaster - seasonal naive (challenger)",
         card={"impl": "seasonal_naive", "method": "Seasonal naive quantiles over the same weekday"}),
    dict(model_id="m1.buffer_mc", version="1.0.0", module="M1", kind="simulator", status="production",
         name="Minimum intraday buffer (Monte Carlo quantile)", card={"spec": "B3.1(a)"}),
    dict(model_id="m1.release_milp", version="1.0.0", module="M1", kind="optimizer", status="production",
         name="Payment release scheduling MILP", card={"spec": "B3.1(b)", "solver": "HiGHS"}),
    dict(model_id="m1.reroute_lp", version="1.0.0", module="M1", kind="optimizer", status="production",
         name="Provider-outage rerouting LP (min-cost flow)", card={"spec": "B3.1(c)", "solver": "HiGHS"}),
    dict(model_id="m1.credit_lp", version="1.0.0", module="M1", kind="optimizer", status="production",
         name="Intraday credit and collateral LP", card={"spec": "BR-LPR-08", "solver": "HiGHS"}),
    dict(model_id="m2.pd_scorecard", version="1.0.0", module="M2", kind="scoring", status="production",
         name="PD logistic scorecard", card={"method": "Logistic regression, standardised features, reason codes"}),
    dict(model_id="m2.lgd_model", version="1.0.0", module="M2", kind="scoring", status="production",
         name="LGD regression (logit scale)", card={"method": "Linear regression on logit(LGD)"}),
    dict(model_id="m2.allocation_milp", version="1.0.0", module="M2", kind="optimizer", status="production",
         name="Credit allocation MILP + epsilon-constraint frontier", card={"spec": "B3.2", "solver": "HiGHS"}),
    dict(model_id="m3.aml_classifier", version="1.0.0", module="M3", kind="scoring", status="production",
         name="AML alert classifier - LightGBM + isotonic calibration", card={"explainability": "TreeSHAP"}),
    dict(model_id="m3.aml_classifier", version="1.1.0", module="M3", kind="scoring", status="submitted",
         role="challenger", name="AML alert classifier v1.1 (graph features)", card={"note": "Awaiting validation"}),
    dict(model_id="m3.triage_cpsat", version="1.0.0", module="M3", kind="optimizer", status="production",
         name="Alert triage & assignment (CP-SAT)", card={"spec": "B3.3", "solver": "OR-Tools CP-SAT"}),
    dict(model_id="m4.risk_score", version="1.0.0", module="M4", kind="scoring", status="production",
         name="CAMELS + IT composite risk score", card={"weights": "Supervision department, validated"}),
    dict(model_id="m4.schedule_cpsat", version="1.0.0", module="M4", kind="optimizer", status="production",
         name="Inspection calendar (CP-SAT)", card={"spec": "B3.4", "solver": "OR-Tools CP-SAT"}),
    dict(model_id="studio.vasicek_mc", version="1.0.0", module="STUDIO", kind="simulator", status="production",
         name="Macro-to-credit Vasicek Monte Carlo", card={"spec": "B3.5"}),
    dict(model_id="studio.deposit_run_mc", version="1.0.0", module="STUDIO", kind="simulator", status="production",
         name="Deposit-run Monte Carlo", card={"spec": "B3.5"}),
    dict(model_id="studio.eisenberg_noe", version="1.0.0", module="STUDIO", kind="simulator", status="production",
         name="Eisenberg-Noe clearing + DebtRank", card={"spec": "B3.5"}),
    dict(model_id="studio.payment_des", version="1.0.0", module="STUDIO", kind="simulator", status="production",
         name="Payment queue discrete-event simulation (SimPy)", card={"spec": "B3.5"}),
    dict(model_id="assistant.config", version="1.0.0", module="AST", kind="llm_config", status="production",
         name="QARAR Assistant prompt, tool schemas and verifier", card={"spec": "B6"}),
]


def seed(s: Session) -> None:
    if s.execute(select(ModelVersion).limit(1)).first():
        return
    for row in SEED:
        s.add(ModelVersion(role=row.pop("role", "champion"), **row))
    audit.record(s, "system", "registry.seeded", "model_registry", "all", {"count": len(SEED)})


def list_models(s: Session) -> list[ModelVersion]:
    return list(s.execute(select(ModelVersion).order_by(ModelVersion.model_id, ModelVersion.version)).scalars())


def production_versions(s: Session, module: str) -> dict[str, str]:
    """Resolve the production version of every model a module needs; raise if any is missing (GOV-04)."""
    out = {}
    for mid in MODULE_MODELS.get(module, []):
        mv = s.execute(select(ModelVersion).where(ModelVersion.model_id == mid,
                                                  ModelVersion.status == "production")).scalar_one_or_none()
        if mv is None:
            raise conflict(f"Model '{mid}' has no validated production version; module {module} cannot run (GOV-04)",
                           model_id=mid)
        out[mid] = mv.version
    return out


def implementations(s: Session, module: str, *, shadow: bool = False) -> dict[str, str]:
    """model_id -> implementation key that must run: the production version's, or in shadow mode the validated
    challenger's when one exists (B8 champion-challenger). Modules never choose a model themselves (GOV-04)."""
    out = {}
    for mid in MODULE_MODELS.get(module, []):
        rows = list(s.execute(select(ModelVersion).where(ModelVersion.model_id == mid)).scalars())
        prod = next((r for r in rows if r.status == "production"), None)
        pick = prod
        if shadow:
            pick = next((r for r in rows if r.status == "validated" and r.role == "challenger"), prod)
        if pick is not None and (pick.card or {}).get("impl"):
            out[mid] = pick.card["impl"]
    return out


def _get(s: Session, model_id: str, version: str) -> ModelVersion:
    mv = s.get(ModelVersion, (model_id, version))
    if mv is None:
        raise not_found("model version", f"{model_id}@{version}")
    return mv


def submit(s: Session, p: Principal, model_id: str, version: str) -> ModelVersion:
    mv = _get(s, model_id, version)
    if mv.status != "development":
        raise conflict(f"Only development versions can be submitted (current: {mv.status})")
    mv.status, mv.updated_at = "submitted", utcnow()
    audit.record(s, p.username, "model.submitted", "model_version", f"{model_id}@{version}")
    return mv


def validate(s: Session, p: Principal, model_id: str, version: str, outcome: str, report: dict[str, Any]) -> ModelVersion:
    if not p.has(Role.VALIDATOR):
        raise forbidden("Only the model validator can validate models")
    mv = _get(s, model_id, version)
    if mv.status not in ("submitted", "suspended"):
        raise conflict(f"Only submitted or suspended versions can be validated (current: {mv.status})")
    if outcome not in ("approve", "approve_with_conditions", "reject"):
        raise conflict("outcome must be approve | approve_with_conditions | reject")
    mv.status = "rejected" if outcome == "reject" else "validated"
    mv.validation = {"outcome": outcome, "validator": p.username, "at": utcnow().isoformat(), **report}
    mv.updated_at = utcnow()
    audit.record(s, p.username, f"model.validation.{outcome}", "model_version", f"{model_id}@{version}", report)
    return mv


def promote(s: Session, p: Principal, model_id: str, version: str) -> ModelVersion:
    if not p.has(Role.VALIDATOR):
        raise forbidden("Only the validator role can promote to production")
    mv = _get(s, model_id, version)
    if mv.status != "validated":
        raise conflict(f"Only validated versions can be promoted (current: {mv.status})")
    for other in s.execute(select(ModelVersion).where(ModelVersion.model_id == model_id,
                                                      ModelVersion.status == "production")).scalars():
        other.status, other.role = "validated", "challenger"  # kept for instant rollback
        audit.record(s, p.username, "model.demoted", "model_version", f"{model_id}@{other.version}")
    mv.status, mv.role, mv.updated_at = "production", "champion", utcnow()
    audit.record(s, p.username, "model.promoted", "model_version", f"{model_id}@{version}")
    return mv


def to_dict(mv: ModelVersion) -> dict[str, Any]:
    return {"model_id": mv.model_id, "version": mv.version, "module": mv.module, "kind": mv.kind, "name": mv.name,
            "status": mv.status, "role": mv.role, "card": mv.card, "metrics": mv.metrics, "validation": mv.validation,
            "updated_at": mv.updated_at.isoformat() if mv.updated_at else None}
