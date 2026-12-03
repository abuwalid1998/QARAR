"""TS-07 optimize-svc shared machinery.

Formulations are written once in Pyomo (or CP-SAT for scheduling/assignment); the solver is a
configuration choice (B1 principle 3). HiGHS is the open-source default; Gurobi/CPLEX drop in by
name. Interactive runs: 60 s / 1% gap. Batch runs: 15 min / 0.1% gap. On hitting the time limit the
best feasible solution is returned with the remaining gap reported (B3 solver policy).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

import highspy
import pyomo
import pyomo.environ as pyo
from pyomo.opt import TerminationCondition

def _highs_version() -> str:
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    return f"{h.versionMajor()}.{h.versionMinor()}.{h.versionPatch()}"


SOLVER_VERSIONS = {"highs": _highs_version(), "pyomo": pyomo.version.version}
# HiGHS runs a process-global task scheduler that is not safe to drive from several Python threads at once,
# so HiGHS solves are serialised in-process. Parallelism across runs comes from model building, Monte Carlo
# and CP-SAT; in deployment, solver workers scale out as separate processes/pods (NFR-T-06).
_HIGHS_LOCK = threading.Lock()


@dataclass
class SolverPolicy:
    time_limit_s: float = 60.0
    mip_gap: float = 0.01
    solver: str = "highs"
    deadline: float | None = None  # time.perf_counter() by which the whole run must finish (set by the orchestrator)

    @classmethod
    def for_mode(cls, mode: str, time_limit_s: float | None = None, *, start: float | None = None,
                 reserve_s: float | None = None) -> SolverPolicy:
        """The run's time limit is a budget for the whole run (NFR-T-01/02): model building, solving and reporting.
        ``start`` anchors the deadline; ``reserve_s`` (default 8% of the limit, at least 10 s) is kept back for
        post-processing the results."""
        tl = time_limit_s or (900.0 if mode == "batch" else 60.0)
        reserve_s = max(10.0, 0.08 * tl) if reserve_s is None else reserve_s
        gap = 0.001 if mode == "batch" else 0.01
        return cls(tl, gap, deadline=(start + tl - reserve_s) if start is not None else None)

    def remaining(self, floor: float = 5.0) -> float:
        """Seconds a solver may use now: the time limit, capped by what is left before the run's deadline."""
        if self.deadline is None:
            return self.time_limit_s
        return max(floor, min(self.time_limit_s, self.deadline - time.perf_counter()))


@dataclass
class SolveOutcome:
    status: str  # optimal | feasible | infeasible | unbounded | error
    objective: float | None
    solve_time_s: float
    solver: str
    mip_gap: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in ("optimal", "feasible")

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "objective": self.objective, "solve_time_s": round(self.solve_time_s, 4),
                "solver": self.solver, "mip_gap": self.mip_gap, **self.detail}


class _NullLock:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *_: Any) -> None:
        return None


def solve_pyomo(model: pyo.ConcreteModel, policy: SolverPolicy, *, duals: bool = False) -> SolveOutcome:
    if duals and not hasattr(model, "dual"):
        model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    opt = pyo.SolverFactory(policy.solver)
    limit = policy.remaining()
    opts = {"time_limit": limit, "mip_rel_gap": policy.mip_gap, "random_seed": 1, "threads": 1}
    if policy.solver != "highs":
        opts = {"TimeLimit": limit, "MIPGap": policy.mip_gap}
    with _HIGHS_LOCK if policy.solver == "highs" else _NullLock():
        t0 = time.perf_counter()
        res = opt.solve(model, options=opts, load_solutions=False)
        dt = time.perf_counter() - t0
    tc = res.solver.termination_condition
    has_solution = len(res.solution) > 0 if hasattr(res, "solution") else False
    if tc == TerminationCondition.optimal:
        status = "optimal"
    elif tc in (TerminationCondition.maxTimeLimit, TerminationCondition.maxIterations) and has_solution:
        status = "feasible"
    elif tc in (TerminationCondition.infeasible, TerminationCondition.infeasibleOrUnbounded):
        status = "infeasible"
    elif tc == TerminationCondition.unbounded:
        status = "unbounded"
    else:
        status = "feasible" if has_solution else "error"
    if status in ("optimal", "feasible"):
        model.solutions.load_from(res)
    obj = None
    if status in ("optimal", "feasible"):
        objective = next(model.component_data_objects(pyo.Objective, active=True))
        obj = float(pyo.value(objective))
    gap = None
    try:
        lb, ub = res.problem.lower_bound, res.problem.upper_bound
        if lb is not None and ub is not None and abs(ub) not in (float("inf"),) and abs(lb) != float("inf"):
            gap = abs(ub - lb) / max(1e-9, abs(ub), abs(lb))
    except Exception:  # pragma: no cover - solver-specific metadata
        gap = None
    return SolveOutcome(status, obj, dt, f"{policy.solver} {SOLVER_VERSIONS.get(policy.solver, '')}".strip(),
                        mip_gap=gap)


def binding_constraints(model: pyo.ConcreteModel, *, tol: float = 1e-6, limit: int = 50,
                        labels: dict[str, str] | None = None, include_equalities: bool = False,
                        families: set[str] | None = None) -> list[dict[str, Any]]:
    """Constraints at their bound, with duals (shadow prices) when the model is an LP (BR-CORE-06)."""
    out = []
    has_dual = hasattr(model, "dual")
    for c in model.component_data_objects(pyo.Constraint, active=True):
        if (c.equality and not include_equalities) or (families and c.parent_component().name not in families):
            continue
        body = pyo.value(c.body)
        for bound, kind in ((c.upper, "<="), (c.lower, ">=")):
            if bound is None:
                continue
            b = pyo.value(bound)
            if abs(body - b) <= tol * max(1.0, abs(b)):
                if c.equality and kind == ">=":
                    continue
                dual = model.dual.get(c) if has_dual else None
                name = c.parent_component().name
                out.append({"constraint": c.name, "family": (labels or {}).get(name, name),
                            "sense": "=" if c.equality else kind, "limit": round(b, 6),
                            "dual": None if dual is None else round(float(dual), 6)})
                break
    out.sort(key=lambda x: -abs(x["dual"] or 0))
    return out[:limit]
