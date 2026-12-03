"""TS-10 run-orchestrator: snapshot -> forecast -> optimize -> simulate -> explain (B2).

v1.0.0 reference deployment uses Temporal workflows; this in-process orchestrator implements the same
stages, retries-free, on a bounded worker pool (NFR-T-06: parallel runs, queued beyond the limit).
Every run is idempotent, keyed by ``run_id``, and reproducible from its snapshot + model versions +
seed + solver version (NFR-T-10).
"""

from __future__ import annotations

import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core.config import get_settings
from ..core.db import Problem, Recommendation, Run, Scenario, session_scope
from ..core.errors import conflict, forbidden, not_found, unprocessable
from ..core.security import Principal
from ..core.util import canonical_json, new_id, sha256_hex, to_jsonable, utcnow
from ..data import snapshot
from ..optimize.common import SOLVER_VERSIONS, SolverPolicy
from ..registry import service as registry
from ..scenarios.schema import ProblemIn, RunIn, parse_scenario_ref
from . import modules

_executor: ThreadPoolExecutor | None = None
_events: dict[str, list[dict[str, Any]]] = {}
_events_lock = threading.Lock()


def executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=get_settings().max_parallel_runs, thread_name_prefix="qarar-run")
    return _executor


def emit(run_id: str, stage: str, **data: Any) -> None:
    with _events_lock:
        _events.setdefault(run_id, []).append({"ts": utcnow().isoformat(), "stage": stage, **to_jsonable(data)})


def events(run_id: str, since: int = 0) -> list[dict[str, Any]]:
    with _events_lock:
        return list(_events.get(run_id, [])[since:])


# ------------------------------------------------------------------------------------------- problems
def create_problem(s: Session, p: Principal, body: ProblemIn) -> Problem:
    merged = modules.defaults(body.module)
    merged.update(body.parameters)
    merged.update(body.constraints)
    merged.update(body.objective)
    if body.scenario_ref:
        _resolve_scenario(s, body.scenario_ref)
    pr = Problem(id=new_id("prb"), module=body.module, scenario_ref=body.scenario_ref, objective=body.objective,
                 constraints=body.constraints, parameters=merged, created_by=p.username)
    s.add(pr)
    s.flush()
    audit.record(s, p.username, "problem.created", "decision_problem", pr.id,
                 {"module": pr.module, "scenario_ref": pr.scenario_ref, "parameters": merged})
    return pr


def _resolve_scenario(s: Session, ref: str) -> Scenario:
    sid, ver = parse_scenario_ref(ref)
    q = select(Scenario).where(Scenario.id == sid)
    q = q.where(Scenario.version == ver) if ver else q.order_by(Scenario.version.desc())
    sc = s.execute(q.limit(1)).scalar_one_or_none()
    if sc is None:
        raise unprocessable(f"scenario '{ref}' not found")
    return sc


# ------------------------------------------------------------------------------------------------ runs
def create_run(s: Session, p: Principal, body: RunIn) -> Run:
    if body.problem_id:
        pr = s.get(Problem, body.problem_id)
        if pr is None:
            raise not_found("decision problem", body.problem_id)
    elif body.problem:
        pr = create_problem(s, p, body.problem)
    else:
        raise unprocessable("Provide problem_id or an inline problem")
    if pr.scenario_ref:
        sc = _resolve_scenario(s, pr.scenario_ref)
        if sc.status == "draft" and sc.owner != p.username:
            raise forbidden("Draft scenarios can only be run by their owner until confirmed")
    from ..scenarios.schema import modules_for
    edition = get_settings().edition
    if pr.module not in modules_for(edition):
        raise forbidden(f"Module {pr.module} is not part of the {edition} edition")
    versions = registry.production_versions(s, pr.module)  # GOV-04: validated models only
    settings = get_settings()
    tl = body.time_limit_s or (settings.batch_time_limit_s if body.mode == "batch" else settings.interactive_time_limit_s)
    run = Run(id=new_id("run"), problem_id=pr.id, module=pr.module, mode=body.mode, seed=body.seed, time_limit_s=tl,
              monte_carlo_paths=body.monte_carlo_paths, created_by=p.username, model_versions=versions,
              solver={"versions": SOLVER_VERSIONS, "shadow": body.shadow})
    s.add(run)
    s.flush()
    audit.record(s, p.username, "run.created", "run", run.id,
                 {"problem_id": pr.id, "module": pr.module, "mode": body.mode, "seed": body.seed,
                  "model_versions": versions, "shadow": body.shadow})
    emit(run.id, "queued")
    return run


def dispatch(run_id: str) -> None:
    executor().submit(execute, run_id)


def _strip_volatile(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_volatile(v) for k, v in obj.items() if k not in ("solve_time_s", "timings")}
    if isinstance(obj, list):
        return [_strip_volatile(v) for v in obj]
    return obj


def results_digest(results: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(_strip_volatile(results)))


def execute(run_id: str) -> None:
    """Runs in a worker thread. Each stage is logged and timed; failures are captured, never raised."""
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None or run.status not in ("queued",):
            return
        pr = s.get(Problem, run.problem_id)
        shocks = []
        if pr.scenario_ref:
            shocks = _resolve_scenario(s, pr.scenario_ref).shocks
        run.status, run.stage, run.started_at = "running", "snapshot", utcnow()
        params = dict(pr.parameters)
        module = run.module
        seed, paths, mode, tl = run.seed, run.monte_carlo_paths, run.mode, run.time_limit_s
        shadow = bool((run.solver or {}).get("shadow"))
        impls = registry.implementations(s, module, shadow=shadow)
    emit(run_id, "running")
    timings: dict[str, float] = {}
    try:
        h = modules.HANDLERS[module]
        t0 = time.perf_counter()
        ctx = modules.Ctx(params=params, shocks=shocks, seed=seed, paths=paths,
                          policy=SolverPolicy.for_mode(mode, tl, start=t0), shadow=shadow, impls=impls)
        inputs = h.inputs(ctx)
        dq = modules.data_quality(module, inputs)
        if dq is not None and not dq["passed"]:  # BR-CORE-03: block the run on critical DQ failures
            raise _Blocked(dq)
        digest, _ = snapshot.freeze({"module": module, "params": params, "shocks": shocks, "inputs": inputs})
        timings["snapshot_s"] = round(time.perf_counter() - t0, 4)
        emit(run_id, "snapshot", snapshot_hash=digest, data_quality=dq and {"passed": dq["passed"]})
        _set(run_id, stage="compute", snapshot_hash=digest)
        t1 = time.perf_counter()
        out = h.compute(ctx, inputs)
        timings["compute_s"] = round(time.perf_counter() - t1, 4)
        emit(run_id, "computed")
        status = out.pop("status", "succeeded")
        rec = out.pop("recommendation", None)
        out["data_quality"] = dq
        out["scenario"] = {"ref": pr.scenario_ref, "shocks": shocks}
        out["parameters"] = params
        out = to_jsonable(out)
        out["results_sha256"] = results_digest(out)
        timings["total_s"] = round(time.perf_counter() - t0, 4)
        with session_scope() as s:
            run = s.get(Run, run_id)
            run.results, run.status, run.stage, run.finished_at = out, status, "done", utcnow()
            run.timings = timings
            solve = (out.get("results") or {}).get("solve") or {}
            run.solver = {**(run.solver or {}), "status": solve.get("status"), "mip_gap": solve.get("mip_gap"),
                          "solver": solve.get("solver")}
            audit.record(s, run.created_by, f"run.{status}", "run", run_id,
                         {"snapshot_hash": run.snapshot_hash, "results_sha256": out["results_sha256"],
                          "invariants": out.get("invariants"), "timings": timings})
            if rec and status == "succeeded" and not shadow:
                r = Recommendation(id=new_id("rec"), run_id=run_id, module=module, title=rec["title"],
                                   summary={"headline": out.get("headline"), "kpis": out.get("kpis")},
                                   maker=run.created_by, levels_required=levels_for(module))
                s.add(r)
                s.flush()
                audit.record(s, run.created_by, "recommendation.drafted", "recommendation", r.id, {"run_id": run_id})
            if not shadow:
                _after_run(s, run, status, out)
        emit(run_id, "done", status=status)
    except _Blocked as b:
        _fail(run_id, "blocked", {"title": "Data-quality check failed", "data_quality": b.dq}, timings)
    except Exception as e:  # noqa: BLE001 - captured into the run record
        _fail(run_id, "failed", {"title": type(e).__name__, "detail": str(e), "trace": traceback.format_exc()[-2000:]},
              timings)


class _Blocked(Exception):
    def __init__(self, dq: dict[str, Any]):
        super().__init__("data quality")
        self.dq = dq


def _set(run_id: str, **kw: Any) -> None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        for k, v in kw.items():
            setattr(run, k, v)


def _fail(run_id: str, status: str, err: dict[str, Any], timings: dict[str, float]) -> None:
    with session_scope() as s:
        run = s.get(Run, run_id)
        run.status, run.stage, run.error, run.finished_at, run.timings = status, "done", to_jsonable(err), utcnow(), timings
        audit.record(s, run.created_by, f"run.{status}", "run", run_id, {"error": err.get("title")})
        _after_run(s, run, status, {"error": err})
    emit(run_id, "done", status=status, error=err.get("title"))


ROUTES = {"M1": "/liquidity", "M2": "/credit", "M3": "/aml", "M4": "/supervision", "STUDIO": "/studio"}


def run_link(run: Run) -> str:
    base = ROUTES.get(run.module.split(".")[0], "/")
    return f"{base}?m={run.module}&run={run.id}"


def breaches(module: str, status: str, out: dict[str, Any]) -> list[tuple[str, str]]:
    """Threshold breaches worth an alert (BR-CORE-13), as (en, ar) messages."""
    msgs: list[tuple[str, str]] = []
    if status in ("failed", "blocked"):
        return [(f"Run {status}: {(out.get('error') or {}).get('title', '')}", f"فشل التشغيل ({status})")]
    if status == "infeasible":
        msgs.append(((out.get("headline") or {}).get("en", "No feasible solution"), (out.get("headline") or {}).get("ar", "لا يوجد حل ممكن")))
    inv = out.get("invariants") or {}
    if inv and not inv.get("passed", True):
        msgs.append(("Invariant checks failed: " + "; ".join(inv.get("errors", [])), "فشلت فحوص الثوابت"))
    k = {x["key"]: x["value"] for x in out.get("kpis") or []}
    p = out.get("parameters") or {}
    if module == "M1.buffer" and isinstance(k.get("rule_breach_prob"), (int, float)) and k["rule_breach_prob"] > float(p.get("alpha", 0.001)):
        msgs.append((f"Rule-based buffer breaches the settlement-failure threshold (probability {k['rule_breach_prob']:.4f})",
                     "الاحتياطي القائم على القواعد يتجاوز عتبة فشل التسوية"))
    if module == "M1.outage_reroute" and isinstance(k.get("priority_routable"), (int, float)) and k["priority_routable"] < 95:
        msgs.append((f"Only {k['priority_routable']:.1f}% of priority volume can be rerouted (target ≥ 95%)",
                     "نسبة المدفوعات ذات الأولوية القابلة لإعادة التوجيه أقل من 95%"))
    if module == "M3.triage" and isinstance(k.get("escalations"), (int, float)) and k["escalations"] > 0:
        msgs.append((f"{int(k['escalations'])} AML alerts will breach their SLA and need escalation",
                     f"{int(k['escalations'])} تنبيهات ستتجاوز مهلة الخدمة وتحتاج تصعيدًا"))
    if module == "STUDIO.credit_stress" and isinstance(k.get("weak"), (int, float)) and k["weak"] > 0:
        msgs.append((f"{int(k['weak'])} banks show >1% probability of capital depletion", "بنوك معرضة لاستنزاف رأس المال"))
    return msgs


def _after_run(s: Session, run: Run, status: str, out: dict[str, Any]) -> None:
    from ..core.db import Schedule
    from ..notify import service as notify

    link = run_link(run)
    hl = out.get("headline") or {}
    notify.notify(s, [run.created_by], "run_completed", hl.get("en") or f"Run {run.id} {status}",
                  hl.get("ar") or f"التشغيل {run.id}: {status}", link=link, data={"run_id": run.id, "status": status},
                  email=False)
    sch = s.get(Schedule, (run.solver or {}).get("schedule_id", "")) if (run.solver or {}).get("schedule_id") else None
    audience = [run.created_by] + (list(sch.recipients) if sch else [])
    if sch and sch.send_report and status == "succeeded":
        notify.notify(s, list(sch.recipients), "report_ready", f"Scheduled report: {sch.name}",
                      f"تقرير مجدول: {sch.name}", link=link, data={"run_id": run.id, "schedule_id": sch.id},
                      attachment_run_id=run.id)
    for en, ar in breaches(run.module, status, out):
        notify.notify(s, audience, "threshold_breach", en, ar, link=link, data={"run_id": run.id})


LEVELS = {"M2.allocation": 2, "M4.schedule": 2}


def levels_for(module: str) -> int:
    return LEVELS.get(module, 1)


def get_run(s: Session, run_id: str) -> Run:
    run = s.get(Run, run_id)
    if run is None:
        raise not_found("run", run_id)
    return run


def run_summary(run: Run) -> dict[str, Any]:
    res = run.results or {}
    return {"run_id": run.id, "problem_id": run.problem_id, "module": run.module, "mode": run.mode, "status": run.status,
            "stage": run.stage, "seed": run.seed, "monte_carlo_paths": run.monte_carlo_paths,
            "created_by": run.created_by, "created_at": run.created_at.isoformat() if run.created_at else None,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "snapshot_hash": run.snapshot_hash, "solver": run.solver, "model_versions": run.model_versions,
            "timings": run.timings, "headline": res.get("headline"), "error": run.error}


def compare(s: Session, run_ids: list[str]) -> dict[str, Any]:
    """BR-SCN-04: side-by-side KPI comparison of up to 4 runs, with differences vs the first."""
    if not 2 <= len(run_ids) <= 4:
        raise unprocessable("Compare between 2 and 4 runs")
    runs = [get_run(s, r) for r in run_ids]
    for r in runs:
        if r.status != "succeeded":
            raise conflict(f"run {r.id} has status {r.status}")
    base = {k["key"]: k for k in runs[0].results.get("kpis", [])}
    keys = list(base)
    for r in runs[1:]:
        for k in r.results.get("kpis", []):
            if k["key"] not in keys:
                keys.append(k["key"])
    rows = []
    for key in keys:
        row: dict[str, Any] = {"key": key}
        vals = []
        for r in runs:
            k = next((x for x in r.results.get("kpis", []) if x["key"] == key), None)
            if k and not row.get("label_en"):
                row |= {"label_en": k["label_en"], "label_ar": k["label_ar"], "unit": k["unit"]}
            vals.append(k["value"] if k else None)
        row["values"] = vals
        b = vals[0]
        row["delta_vs_first"] = [None if not isinstance(v, (int, float)) or not isinstance(b, (int, float)) or isinstance(v, bool)
                                 else round(v - b, 4) for v in vals]
        rows.append(row)
    return {"runs": [run_summary(r) | {"scenario": (r.results or {}).get("scenario")} for r in runs], "kpis": rows}


def replay(s: Session, p: Principal, run_id: str) -> Run:
    """Re-execute a past run with the same problem, seed and mode; the result digest must match (NFR-T-10)."""
    orig = get_run(s, run_id)
    body = RunIn(problem_id=orig.problem_id, mode=orig.mode, time_limit_s=orig.time_limit_s,
                 monte_carlo_paths=orig.monte_carlo_paths, seed=orig.seed)
    new = create_run(s, p, body)
    new.solver = {**(new.solver or {}), "replay_of": run_id}
    audit.record(s, p.username, "run.replay_requested", "run", new.id, {"replay_of": run_id})
    return new
