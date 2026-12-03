"""Benchmark every module at the B10 "standard size" through the real orchestrator (NFR-T-01/02).

Each case runs end to end: inputs -> data-quality rules -> frozen snapshot -> forecast/optimize/simulate ->
invariants -> results. Usage (from backend/):  python -m bench.bench_standard [--repeat 3] [--only M3.triage]
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="qarar-bench-"))
os.environ.setdefault("QARAR_DATABASE_URL", f"sqlite:///{_tmp / 'bench.db'}")
os.environ.setdefault("QARAR_SNAPSHOT_DIR", str(_tmp / "snapshots"))
os.environ.setdefault("QARAR_SCHEDULER", "off")

from qarar.core.db import Run, session_scope  # noqa: E402
from qarar.core.security import DEV_DIRECTORY  # noqa: E402
from qarar.main import bootstrap  # noqa: E402
from qarar.runs import service as runs  # noqa: E402
from qarar.scenarios.schema import ProblemIn, RunIn  # noqa: E402

# B10 "Standard problem sizes (v1.0.0 reference)"
STANDARD = [
    ("M1.buffer", "25 participants, 96 x 15-min buckets", {"bucket_minutes": 15}, None),
    ("M1.schedule", "5,000 queued payments, 96 x 15-min buckets", {"n_payments": 5000, "bucket_minutes": 15, "intraday_credit": 60}, None),
    ("M1.outage_reroute", "25 institutions (275 segments), 10 channels, 48 h", {"n_institutions": 25}, "outage"),
    ("M1.system_heatmap", "25 participants, correlated paths", {"n_participants": 25}, None),
    ("M2.allocation", "5,000 applications, 30 sectors", {"n_applications": 5000, "budget": 900, "el_max": 10, "rwa_max": 800}, None),
    ("M3.triage", "10,000 alerts, 50 analysts", {"n_alerts": 10000, "n_analysts": 50, "capacity_multiplier": 3}, None),
    ("M4.schedule", "60 institutions, 12 months, 15 teams", {"n_institutions": 60, "n_teams": 15}, None),
    ("STUDIO.credit_stress", "10,000 paths, 25 banks", {"n_banks": 25}, None),
    ("STUDIO.contagion", "25 banks", {"n_banks": 25}, None),
    ("STUDIO.deposit_run", "10,000 paths, 25 banks", {"n_banks": 25}, None),
]


# B10 "Large size (batch)": target <= 15 min with the best feasible solution and its gap reported (NFR-T-02)
LARGE = [
    ("M1.schedule", "50,000 queued payments, 96 x 15-min buckets", {"n_payments": 50000, "bucket_minutes": 15, "intraday_credit": 60}, None),
    ("M2.allocation", "50,000 applications", {"n_applications": 50000, "budget": 9000, "el_max": 100, "rwa_max": 8000}, None),
    ("M3.triage", "100,000 alerts, 300 analysts", {"n_alerts": 100000, "n_analysts": 300, "capacity_multiplier": 5}, None),
    ("M4.schedule", "300 institutions, 12 months, 60 teams", {"n_institutions": 300, "n_teams": 60}, None),
    ("STUDIO.credit_stress", "100,000 paths, 25 banks", {"n_banks": 25}, "paths:100000"),
]


def run_case(module: str, params: dict, scenario: str | None, mode: str) -> dict:
    owner = DEV_DIRECTORY["omar.overseer"]
    with session_scope() as s:
        ref = None
        if scenario == "outage":
            from qarar.core.db import Scenario
            sc = s.query(Scenario).filter(Scenario.name.like("Provider X outage%")).first()
            ref = f"{sc.id}@v{sc.version}"
        paths = int(scenario.split(":")[1]) if scenario and scenario.startswith("paths:") else 10_000
        run = runs.create_run(s, owner, RunIn(problem=ProblemIn(module=module, parameters=params, scenario_ref=ref),
                                              mode=mode, monte_carlo_paths=paths, seed=20261202))
        rid = run.id
    t0 = time.perf_counter()
    runs.execute(rid)
    wall = time.perf_counter() - t0
    with session_scope() as s:
        r = s.get(Run, rid)
        solve = ((r.results or {}).get("results") or {}).get("solve") or {}
        return {"module": module, "status": r.status, "wall_s": round(wall, 2), "timings": r.timings,
                "solver_status": solve.get("status"), "mip_gap": solve.get("mip_gap"),
                "invariants_passed": ((r.results or {}).get("invariants") or {}).get("passed"),
                "headline": ((r.results or {}).get("headline") or {}).get("en"), "error": (r.error or {}).get("detail")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", default=None)
    ap.add_argument("--mode", default="interactive")
    ap.add_argument("--json", default=None)
    ap.add_argument("--size", choices=["standard", "large"], default="standard")
    a = ap.parse_args()
    if a.size == "large":
        a.mode = "batch"
    limit = 60 if a.size == "standard" else 900
    bootstrap()
    out = []
    for module, size, params, scn in (STANDARD if a.size == "standard" else LARGE):
        if a.only and module != a.only:
            continue
        times, last = [], None
        for _ in range(a.repeat):
            last = run_case(module, params, scn, a.mode)
            times.append(last["wall_s"])
        p95 = sorted(times)[max(0, int(round(0.95 * len(times))) - 1)]
        import resource
        peak = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024, 2)
        row = {**last, "size": size, "runs": len(times), "median_s": statistics.median(times), "p95_s": p95, "peak_rss_gb": peak,
               "meets_target": p95 <= limit and last["status"] in ("succeeded", "infeasible")}
        out.append(row)
        print(f"{module:22s} {size:45s} median {row['median_s']:7.2f}s  p95 {p95:7.2f}s  {last['status']:10s} "
              f"gap={last['mip_gap']}  inv={last['invariants_passed']}  rss<={peak}GB  {'OK' if row['meets_target'] else 'FAIL'}", flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
