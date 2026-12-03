"""Public REST API ``/api/v1`` (B5). The UI and the Assistant use exactly these endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..assistant import engine as assistant
from ..audit import service as audit
from ..core.config import get_settings
from ..core.db import DataLoad, IdempotencyRecord, Recommendation, Run, get_session, session_scope
from ..core.errors import ProblemError, conflict, forbidden, not_found, unprocessable
from ..core.security import DEV_DIRECTORY, Principal, Role, current_principal, require
from ..core.util import new_id, to_jsonable, utcnow
from ..data import connectors, ingest, quality
from ..data import synthetic as syn
from ..core import calendar as cal
from ..core.db import EmailOutbox, Holiday
from ..decisions import service as decisions
from ..notify import service as notify
from ..scheduling import service as scheduling
from ..registry import service as registry
from ..reports import service as reports
from ..runs import modules
from ..runs import service as runs
from ..scenarios import service as scenarios
from ..scenarios.schema import MODULES, ProblemIn, RunIn, ScenarioIn, modules_for

router = APIRouter(prefix="/api/v1")
ANALYST = require(Role.ANALYST)
ANY_USER = current_principal


# ----------------------------------------------------------------------------------------- idempotency
def _idem_get(s: Session, p: Principal, request: Request, key: str | None) -> JSONResponse | None:
    if not key:
        return None
    rec = s.get(IdempotencyRecord, f"{p.username}:{request.url.path}:{key}")
    if rec:
        return JSONResponse(rec.response, status_code=rec.status_code, headers={"Idempotent-Replay": "true"})
    return None


def _idem_put(s: Session, p: Principal, request: Request, key: str | None, body: Any, status: int) -> JSONResponse:
    body = to_jsonable(body)
    if key:
        s.add(IdempotencyRecord(key=f"{p.username}:{request.url.path}:{key}", response=body, status_code=status))
    return JSONResponse(body, status_code=status)


# ---------------------------------------------------------------------------------------------- meta
@router.get("/meta")
def meta() -> dict[str, Any]:
    st = get_settings()
    return {"product": "QARAR Decision Intelligence Platform", "tagline": "Predict. Optimize. Decide.", "version": __version__,
            "edition": st.edition, "modules": MODULES, "forms": modules.FORM_SPECS,
            "edition_modules": modules_for(st.edition),
            "auth": {"mode": st.auth_mode, "issuer": st.oidc_issuer or None, "client_id": st.oidc_client_id,
                     "audience": st.oidc_audience},
            "dev_users": [{"username": u.username, "display_name": u.display_name, "roles": sorted(r.value for r in u.roles)}
                          for u in DEV_DIRECTORY.values()] if st.auth_mode == "dev" else []}


@router.get("/auth/me")
def me(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    notify.remember(s, p, p.email)  # lets role-addressed notifications and e-mail reach this user
    return {"username": p.username, "display_name": p.display_name, "roles": sorted(r.value for r in p.roles),
            "institutions": sorted(p.institutions), "mfa": p.mfa}


# ------------------------------------------------------------------------------------------- datasets
@router.post("/datasets/{source}/loads", status_code=201)
async def register_load(source: str, entity: str = Form(...), file: UploadFile = File(...),
                        control_total: float | None = Form(None), control_column: str | None = Form(None),
                        p: Principal = Depends(require(Role.DATA_STEWARD)), s: Session = Depends(get_session)) -> dict[str, Any]:
    content = await file.read()
    try:
        df = ingest.parse_file(file.filename or "upload.csv", content)
    except Exception as e:  # noqa: BLE001
        raise unprocessable(f"could not parse file: {e}") from e
    dl = connectors.ingest_frame(s, p, df, source=source, entity=entity, filename=file.filename or "",
                                 control_total=control_total, control_column=control_column)
    return {"load_id": dl.id, "status": dl.status, "rows": dl.rows, "quality": dl.quality, "lineage": dl.lineage}


@router.get("/datasets/loads")
def list_loads(limit: int = Query(100, le=1000), p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [connectors.to_dict(x) for x in s.execute(select(DataLoad).order_by(DataLoad.created_at.desc()).limit(limit)).scalars()]


@router.get("/datasets/loads/{load_id}")
def get_load(load_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    dl = s.get(DataLoad, load_id)
    if dl is None:
        raise not_found("data load", load_id)
    return connectors.to_dict(dl, full=True)


class SourceIn(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    kind: str = Field(pattern="^(sql|rest)$")
    entity: str
    config: dict[str, Any]


@router.get("/datasets/sources")
def list_sources(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from ..core.db import DataSource
    return [{"id": x.id, "name": x.name, "kind": x.kind, "entity": x.entity, "config": x.config, "created_by": x.created_by}
            for x in s.execute(select(DataSource).order_by(DataSource.name)).scalars()]


@router.post("/datasets/sources", status_code=201)
def create_source(body: SourceIn, p: Principal = Depends(require(Role.DATA_STEWARD)), s: Session = Depends(get_session)) -> dict[str, Any]:
    from ..core.db import DataSource
    if body.entity not in quality.DEFAULT_RULES:
        raise unprocessable(f"entity must be one of {sorted(quality.DEFAULT_RULES)}")
    if body.kind == "sql":
        if "query" not in body.config:
            raise unprocessable("SQL sources need config.query")
        connectors.validate_select(body.config["query"])
    if body.kind == "rest" and "url" not in body.config:
        raise unprocessable("REST sources need config.url")
    if any(k.lower() in ("password", "token", "secret", "authorization", "api_key") for k in body.config):
        raise unprocessable("Secrets must not be stored in source definitions; provision them in the platform vault")
    if s.execute(select(DataSource).where(DataSource.name == body.name)).first():
        raise conflict(f"source '{body.name}' already exists")
    src = DataSource(id=new_id("src"), name=body.name, kind=body.kind, entity=body.entity, config=body.config, created_by=p.username)
    s.add(src)
    audit.record(s, p.username, "dataset.source_created", "data_source", src.id, body.model_dump())
    return {"id": src.id, "name": src.name}


@router.post("/datasets/sources/{sid}/pull", status_code=201)
def pull_source(sid: str, p: Principal = Depends(require(Role.DATA_STEWARD)), s: Session = Depends(get_session)) -> dict[str, Any]:
    from ..core.db import DataSource
    src = s.get(DataSource, sid)
    if src is None:
        raise not_found("data source", sid)
    try:
        dl = connectors.pull(s, p, src)
    except ProblemError:
        raise
    except Exception as e:  # noqa: BLE001 - connection or parse failures are reported, never leaked as 500s
        audit.record(s, p.username, "dataset.pull_failed", "data_source", sid, {"error": str(e)[:300]})
        raise ProblemError(502, "Source pull failed", str(e)[:300]) from e
    return connectors.to_dict(dl, full=True)


@router.get("/datasets/{source}/loads/{load_id}/quality")
def load_quality(source: str, load_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    dl = s.get(DataLoad, load_id)
    if dl is None or dl.source != source:
        raise not_found("data load", load_id)
    return {"load_id": dl.id, "status": dl.status, "rows": dl.rows, "quality": dl.quality, "lineage": dl.lineage}


@router.get("/datasets/synthetic")
def synthetic_catalogue(p: Principal = Depends(ANY_USER)) -> dict[str, Any]:
    return syn.describe()


# ------------------------------------------------------------------------------------------ scenarios
@router.post("/scenarios", status_code=201)
def create_scenario(body: ScenarioIn, request: Request, idempotency_key: str | None = Header(None),
                    p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> Any:
    if (r := _idem_get(s, p, request, idempotency_key)) is not None:
        return r
    sc = scenarios.create(s, p, body)
    return _idem_put(s, p, request, idempotency_key, scenarios.to_dict(sc), 201)


@router.get("/scenarios")
def list_scenarios(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [scenarios.to_dict(x) for x in scenarios.latest(s) if x.status != "draft" or x.owner == p.username]


@router.get("/scenarios/{scenario_id}/versions")
def scenario_versions(scenario_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [scenarios.to_dict(x) for x in scenarios.versions(s, scenario_id)]


@router.post("/scenarios/{scenario_id}/versions", status_code=201)
def new_scenario_version(scenario_id: str, body: ScenarioIn, p: Principal = Depends(ANALYST),
                         s: Session = Depends(get_session)) -> dict[str, Any]:
    return scenarios.to_dict(scenarios.create(s, p, body, scenario_id=scenario_id))


class StatusIn(BaseModel):
    status: str = Field(pattern="^(confirmed|approved|retired)$")


@router.post("/scenarios/{scenario_id}/versions/{version}/status")
def scenario_status(scenario_id: str, version: int, body: StatusIn, p: Principal = Depends(ANY_USER),
                    s: Session = Depends(get_session)) -> dict[str, Any]:
    return scenarios.to_dict(scenarios.set_status(s, p, scenario_id, version, body.status))


@router.get("/scenarios/schema")
def scenario_schema() -> dict[str, Any]:
    return ScenarioIn.model_json_schema()


# ------------------------------------------------------------------------------------- problems & runs
@router.post("/problems", status_code=201)
def create_problem(body: ProblemIn, p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> dict[str, Any]:
    pr = runs.create_problem(s, p, body)
    return {"problem_id": pr.id, "module": pr.module, "scenario_ref": pr.scenario_ref, "parameters": pr.parameters}


def _check_scope(p: Principal, params: dict[str, Any]) -> None:
    inst = params.get("institution_id")
    if inst and not p.can_see_institution(inst):
        raise forbidden(f"Your data scope does not include institution {inst}")


@router.post("/runs", status_code=202)
def start_run(body: RunIn, request: Request, idempotency_key: str | None = Header(None),
              p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> Any:
    if (r := _idem_get(s, p, request, idempotency_key)) is not None:
        return r
    if body.problem:
        _check_scope(p, {**modules.defaults(body.problem.module), **body.problem.parameters})
    run = runs.create_run(s, p, body)
    out = runs.run_summary(run)
    resp = _idem_put(s, p, request, idempotency_key, out, 202)
    s.commit()
    runs.dispatch(run.id)
    return resp


@router.get("/runs")
def list_runs(module: str | None = None, limit: int = Query(50, le=500), p: Principal = Depends(ANY_USER),
              s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    q = select(Run).order_by(Run.created_at.desc()).limit(limit)
    if module:
        q = q.where(Run.module == module)
    return [runs.run_summary(r) for r in s.execute(q).scalars()]


@router.get("/runs/{run_id}")
def run_status(run_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    return runs.run_summary(runs.get_run(s, run_id))


def _scoped(results: dict[str, Any], p: Principal) -> dict[str, Any]:
    """ABAC: users scoped to specific institutions never see other institutions' rows (B7)."""
    if "*" in p.institutions:
        return results
    def walk(o: Any) -> Any:
        if isinstance(o, list):
            return [walk(x) for x in o if not (isinstance(x, dict) and "institution_id" in x
                                               and not p.can_see_institution(str(x["institution_id"])))]
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        return o
    return walk(results)


@router.get("/runs/{run_id}/results")
def run_results(run_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    run = runs.get_run(s, run_id)
    if run.status in ("queued", "running"):
        raise conflict(f"run is {run.status}", run_status=run.status)
    if run.results is None:
        raise conflict(f"run ended with status {run.status}", error=run.error)
    rec = s.execute(select(Recommendation).where(Recommendation.run_id == run_id)).scalar_one_or_none()
    return {**runs.run_summary(run), **_scoped(run.results, p), "recommendation_id": rec.id if rec else None,
            "recommendation_status": rec.status if rec else None}


@router.get("/runs/{run_id}/events")
async def run_events(run_id: str, p: Principal = Depends(ANY_USER)) -> StreamingResponse:
    async def gen():
        seen = 0
        for _ in range(2400):  # up to ~10 minutes
            evs = runs.events(run_id, seen)
            for e in evs:
                yield f"event: {e['stage']}\ndata: {json.dumps(e)}\n\n"
                if e["stage"] == "done":
                    return
            seen += len(evs)
            await asyncio.sleep(0.25)
    return StreamingResponse(gen(), media_type="text/event-stream")


class CompareIn(BaseModel):
    run_ids: list[str] = Field(min_length=2, max_length=4)


@router.post("/runs/compare")
def compare_runs(body: CompareIn, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    return runs.compare(s, body.run_ids)


@router.post("/runs/{run_id}/replay", status_code=202)
def replay_run(run_id: str, p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> dict[str, Any]:
    new = runs.replay(s, p, run_id)
    out = runs.run_summary(new)
    s.commit()
    runs.dispatch(new.id)
    return out


@router.get("/runs/{run_id}/reproducibility")
def reproducibility(run_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    run = runs.get_run(s, run_id)
    orig_id = (run.solver or {}).get("replay_of")
    if not orig_id:
        raise unprocessable("run is not a replay")
    orig = runs.get_run(s, orig_id)
    a, b = (orig.results or {}).get("results_sha256"), (run.results or {}).get("results_sha256")
    return {"original": orig_id, "replay": run_id, "original_sha256": a, "replay_sha256": b, "identical": bool(a) and a == b,
            "same_snapshot": orig.snapshot_hash == run.snapshot_hash}


@router.get("/runs/{run_id}/export.{fmt}")
def export(run_id: str, fmt: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> Response:
    run = runs.get_run(s, run_id)
    if not run.results:
        raise conflict("no results to export")
    res = _scoped(run.results, p)
    rows = reports.primary_table(run.module, res)
    audit.record(s, p.username, "export", "run", run_id, {"format": fmt, "rows": len(rows)})
    if fmt == "csv":
        return Response(reports.to_csv(rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{run_id}.csv"'})
    if fmt == "xlsx":
        data = reports.to_xlsx(rows, res.get("kpis", []), run.module, f"{p.username} {utcnow().isoformat(timespec='seconds')}")
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{run_id}.xlsx"'})
    raise unprocessable("format must be csv or xlsx")


# ------------------------------------------------------------------------------------- recommendations
@router.get("/recommendations")
def list_recommendations(status: str | None = None, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [decisions.to_dict(s, r) for r in decisions.listing(s, status)]


@router.get("/recommendations/{rec_id}")
def get_recommendation(rec_id: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    return decisions.to_dict(s, decisions.get(s, rec_id))


class SubmitIn(BaseModel):
    note: str = ""


@router.post("/recommendations/{rec_id}/submit")
def submit_recommendation(rec_id: str, request: Request, body: SubmitIn | None = None, idempotency_key: str | None = Header(None),
                          p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> Any:
    if (r := _idem_get(s, p, request, idempotency_key)) is not None:
        return r
    rec = decisions.submit(s, p, rec_id, (body or SubmitIn()).note)
    return _idem_put(s, p, request, idempotency_key, decisions.to_dict(s, rec), 200)


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|amend|reject)$")
    comment: str = ""
    override: dict[str, Any] | None = None


@router.post("/recommendations/{rec_id}/decision")
def decide(rec_id: str, body: DecisionIn, request: Request, idempotency_key: str | None = Header(None),
           p: Principal = Depends(require(Role.APPROVER)), s: Session = Depends(get_session)) -> Any:
    if (r := _idem_get(s, p, request, idempotency_key)) is not None:
        return r
    rec = decisions.decide(s, p, rec_id, body.decision, body.comment, body.override)
    return _idem_put(s, p, request, idempotency_key, decisions.to_dict(s, rec), 200)


# ---------------------------------------------------------------------------------------------- models
@router.get("/models")
def list_models(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [registry.to_dict(m) for m in registry.list_models(s)]


@router.post("/models/{model_id}/versions/{version}/submit")
def submit_model(model_id: str, version: str, p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> dict[str, Any]:
    return registry.to_dict(registry.submit(s, p, model_id, version))


class ValidateIn(BaseModel):
    outcome: str = Field(pattern="^(approve|approve_with_conditions|reject)$")
    report: dict[str, Any] = Field(default_factory=dict)


@router.post("/models/{model_id}/versions/{version}/validate")
def validate_model(model_id: str, version: str, body: ValidateIn, p: Principal = Depends(require(Role.VALIDATOR)),
                   s: Session = Depends(get_session)) -> dict[str, Any]:
    return registry.to_dict(registry.validate(s, p, model_id, version, body.outcome, body.report))


@router.post("/models/{model_id}/versions/{version}/promote")
def promote_model(model_id: str, version: str, p: Principal = Depends(require(Role.VALIDATOR)),
                  s: Session = Depends(get_session)) -> dict[str, Any]:
    return registry.to_dict(registry.promote(s, p, model_id, version))


@router.get("/models/monitoring")
def model_monitoring(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """Current readings against the B8 thresholds (read-only; ``POST /models/monitoring/run`` acts on them)."""
    from ..registry import monitoring
    rows = []
    for model_id, fn in monitoring.CHECKS.items():
        for r in fn(s):
            rows.append({"model": model_id, **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()}})
    return rows


@router.post("/models/monitoring/run")
def model_monitoring_run(p: Principal = Depends(require(Role.VALIDATOR)), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from ..registry import monitoring
    return monitoring.run_cycle(s, actor=p.username)


# -------------------------------------------------------------------------------------------- assistant
class MessageIn(BaseModel):
    text: str = ""
    confirm: dict[str, Any] | None = None


@router.post("/assistant/sessions/{sid}/messages")
async def assistant_message(sid: str, body: MessageIn, request: Request, p: Principal = Depends(ANY_USER)) -> dict[str, Any]:
    token = request.headers["authorization"].split(" ", 1)[1]

    def audit_cb(session_id: str, text: str, out: dict[str, Any]) -> None:
        with session_scope() as s:
            audit.record(s, p.username, "assistant.exchange", "assistant_session", session_id,
                         {"prompt": assistant.redact(text), "intent": out.get("intent"), "tool_calls": out.get("tool_calls"),
                          "answer": out.get("answer"), "verification": out.get("verification")})
    try:
        return await assistant.handle(request.app, token, p.username, {r.value for r in p.roles}, sid, body.text,
                                      body.confirm, audit_cb)
    except PermissionError as e:
        raise forbidden(str(e)) from e
    except RuntimeError as e:
        raise ProblemError(502, "Tool call failed", str(e)) from e


@router.get("/assistant/sessions/{sid}")
def assistant_history(sid: str, p: Principal = Depends(ANY_USER)) -> list[dict[str, Any]]:
    return assistant.history(sid, p.username)


# ---------------------------------------------------------------------------------------------- reports
class ReportIn(BaseModel):
    run_id: str
    format: str = Field("docx", pattern="^(docx|html|pdf)$")


def _pack(s: Session, p: Principal, run_id: str, fmt: str) -> Response:
    run = runs.get_run(s, run_id)
    if not run.results:
        raise conflict("run has no results")
    rec = s.execute(select(Recommendation).where(Recommendation.run_id == run_id)).scalar_one_or_none()
    rd = decisions.to_dict(s, rec) if rec else None
    data = {**runs.run_summary(run), "results": _scoped(run.results, p)}
    audit.record(s, p.username, "report.generated", "run", run_id, {"format": fmt})
    if fmt == "html":
        return HTMLResponse(reports.decision_pack_html(data, rd, p.username))
    if fmt == "pdf":
        try:
            pdf = reports.decision_pack_pdf(data, rd, p.username)
        except RuntimeError as e:
            raise ProblemError(501, "PDF unavailable", str(e)) from e
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="QARAR-decision-pack-{run_id}.pdf"'})
    return Response(reports.decision_pack_docx(data, rd, p.username),
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="QARAR-decision-pack-{run_id}.docx"'})


@router.post("/reports")
def generate_report(body: ReportIn, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> Response:
    return _pack(s, p, body.run_id, body.format)


@router.get("/reports/{run_id}/decision-pack.{fmt}")
def get_report(run_id: str, fmt: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> Response:
    if fmt not in ("docx", "html", "pdf"):
        raise unprocessable("format must be docx, html or pdf")
    return _pack(s, p, run_id, fmt)


# ------------------------------------------------------------------------------------------------ audit
@router.get("/audit/events")
def audit_events(actor: str | None = None, entity_id: str | None = None, entity_type: str | None = None,
                 action: str | None = None, limit: int = Query(200, le=2000), p: Principal = Depends(require(Role.AUDITOR)),
                 s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [{"seq": e.seq, "ts": e.ts.isoformat(), "actor": e.actor, "action": e.action, "entity_type": e.entity_type,
             "entity_id": e.entity_id, "payload": e.payload, "hash": e.hash, "prev_hash": e.prev_hash}
            for e in audit.query(s, actor=actor, entity_id=entity_id, entity_type=entity_type, action=action, limit=limit)]


@router.get("/audit/verify")
def audit_verify(p: Principal = Depends(require(Role.AUDITOR)), s: Session = Depends(get_session)) -> dict[str, Any]:
    return audit.verify_chain(s)


@router.get("/audit/anchor")
def audit_anchor(p: Principal = Depends(require(Role.AUDITOR)), s: Session = Depends(get_session)) -> dict[str, Any]:
    return audit.anchor(s)


@router.get("/audit/anchors")
def audit_anchors(p: Principal = Depends(require(Role.AUDITOR)), s: Session = Depends(get_session)) -> dict[str, Any]:
    """WORM-anchored daily head hashes and whether the database chain still matches them (GOV-06)."""
    from ..audit import anchors
    return anchors.verify(s)


@router.post("/audit/anchors", status_code=201)
def audit_anchor_now(p: Principal = Depends(require(Role.ADMIN)), s: Session = Depends(get_session)) -> dict[str, Any]:
    from ..audit import anchors
    try:
        return anchors.export(s)
    except RuntimeError as e:
        raise conflict(str(e)) from e


@router.get("/audit/lineage/{rec_id}")
def lineage(rec_id: str, p: Principal = Depends(require(Role.AUDITOR)), s: Session = Depends(get_session)) -> dict[str, Any]:
    """NFR-T-11: full lineage of a recommendation — data, models, parameters, approver — in one call."""
    rec = decisions.get(s, rec_id)
    run = runs.get_run(s, rec.run_id)
    trail = audit.query(s, entity_id=rec.run_id, limit=100) + audit.query(s, entity_id=rec_id, limit=100) \
        + audit.query(s, entity_id=run.problem_id, limit=20)
    return {"recommendation": decisions.to_dict(s, rec), "run": runs.run_summary(run),
            "parameters": (run.results or {}).get("parameters"), "scenario": (run.results or {}).get("scenario"),
            "data_quality": (run.results or {}).get("data_quality"), "results_sha256": (run.results or {}).get("results_sha256"),
            "audit_trail": sorted([{"seq": e.seq, "ts": e.ts.isoformat(), "actor": e.actor, "action": e.action,
                                    "entity_id": e.entity_id, "hash": e.hash} for e in trail], key=lambda x: x["seq"])}


# -------------------------------------------------------------------------------------- dashboard & notify
@router.get("/dashboard")
def dashboard(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    by_status = dict(s.execute(select(Run.status, func.count()).group_by(Run.status)).all())
    pending = decisions.listing(s, "pending")
    latest: dict[str, Any] = {}
    for r in s.execute(select(Run).where(Run.status == "succeeded").order_by(Run.created_at.desc()).limit(100)).scalars():
        if r.module not in latest:
            latest[r.module] = {"run_id": r.id, "headline": (r.results or {}).get("headline"),
                                "kpis": ((r.results or {}).get("kpis") or [])[:4], "finished_at": r.finished_at.isoformat() if r.finished_at else None}
    rec_status = dict(s.execute(select(Recommendation.status, func.count()).group_by(Recommendation.status)).all())
    return {"edition": get_settings().edition, "runs_by_status": by_status, "recommendations_by_status": rec_status,
            "open_approvals": [decisions.to_dict(s, r) for r in pending[:10]], "latest_by_module": latest,
            "audit_chain": audit.verify_chain(s)}


@router.get("/notifications")
def notifications(unread: bool = False, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    """In-app notifications (BR-CORE-13). The same events are e-mailed through the client's SMTP relay."""
    items = notify.for_user(s, p, unread_only=unread)
    unread_n = s.execute(select(func.count()).select_from(notify.Notification).where(
        notify.Notification.username == p.username, notify.Notification.read_at.is_(None))).scalar()
    return {"unread": unread_n, "items": [notify.to_dict(n) for n in items]}


class ReadIn(BaseModel):
    ids: list[int] | None = None


@router.post("/notifications/read")
def notifications_read(body: ReadIn, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    return {"marked": notify.mark_read(s, p, body.ids)}


@router.get("/notifications/outbox")
def outbox(p: Principal = Depends(require(Role.ADMIN)), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    rows = s.execute(select(EmailOutbox).order_by(EmailOutbox.id.desc()).limit(200)).scalars()
    return [{"id": m.id, "to": m.to_addr, "subject": m.subject, "status": m.status, "attempts": m.attempts,
             "last_error": m.last_error, "created_at": m.created_at.isoformat()} for m in rows]


# ------------------------------------------------------------------------------------ calendar & schedules
@router.get("/calendar")
def calendar_month(year: int | None = None, month: int | None = Query(None, ge=1, le=12), p: Principal = Depends(ANY_USER),
                   s: Session = Depends(get_session)) -> dict[str, Any]:
    today = cal.local_now().date()
    return cal.month_view(s, year or today.year, month or today.month)


class HolidayIn(BaseModel):
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    name_en: str = Field(min_length=2, max_length=120)
    name_ar: str = Field(min_length=2, max_length=120)
    payment_systems_open: bool = False


@router.post("/calendar/holidays", status_code=201)
def add_holiday(body: HolidayIn, p: Principal = Depends(require(Role.ADMIN)), s: Session = Depends(get_session)) -> dict[str, Any]:
    from datetime import date as _date
    d = _date.fromisoformat(body.day)
    h = s.get(Holiday, d) or Holiday(day=d, name_en=body.name_en, name_ar=body.name_ar)
    h.name_en, h.name_ar, h.source, h.payment_systems_open = body.name_en, body.name_ar, "manual", body.payment_systems_open
    s.merge(h)
    audit.record(s, p.username, "calendar.holiday_set", "holiday", body.day, body.model_dump())
    return {"day": body.day, "name_en": body.name_en, "name_ar": body.name_ar}


@router.delete("/calendar/holidays/{day}", status_code=204)
def remove_holiday(day: str, p: Principal = Depends(require(Role.ADMIN)), s: Session = Depends(get_session)) -> Response:
    from datetime import date as _date
    h = s.get(Holiday, _date.fromisoformat(day))
    if h is None:
        raise not_found("holiday", day)
    s.delete(h)
    audit.record(s, p.username, "calendar.holiday_removed", "holiday", day)
    return Response(status_code=204)


@router.get("/schedules")
def list_schedules(p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from ..core.db import Schedule
    return [scheduling.to_dict(x) for x in s.execute(select(Schedule).order_by(Schedule.name)).scalars()]


@router.post("/schedules", status_code=201)
def create_schedule(body: scheduling.ScheduleIn, p: Principal = Depends(ANALYST), s: Session = Depends(get_session)) -> dict[str, Any]:
    if body.parameters:
        _check_scope(p, body.parameters)
    return scheduling.to_dict(scheduling.create(s, p, body))


class EnableIn(BaseModel):
    enabled: bool


@router.patch("/schedules/{sid}")
def toggle_schedule(sid: str, body: EnableIn, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    return scheduling.to_dict(scheduling.set_enabled(s, p, sid, body.enabled))


@router.delete("/schedules/{sid}", status_code=204)
def delete_schedule(sid: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> Response:
    scheduling.delete(s, p, sid)
    return Response(status_code=204)


@router.post("/schedules/{sid}/fire", status_code=202)
def fire_schedule(sid: str, p: Principal = Depends(ANY_USER), s: Session = Depends(get_session)) -> dict[str, Any]:
    sch = scheduling.get(s, sid)
    if sch.owner != p.username and Role.ADMIN not in p.roles:
        raise forbidden("Only the schedule owner or an administrator can run it now")
    run_id = scheduling.fire(s, sch, manual_by=p.username)
    s.commit()
    runs.dispatch(run_id)
    return {"run_id": run_id}
