# Performance at the specification's problem sizes (NFR-T-01, NFR-T-02)

`backend/bench/bench_standard.py` runs every module through the real orchestrator. Each run goes through inputs,
data-quality rules, the frozen snapshot, forecast/optimize/simulate, and invariant checks. It is run at the "standard"
and "large" sizes defined in B10.

```bash
cd backend
python -m bench.bench_standard --repeat 3            # standard sizes, interactive policy (60 s, 1% gap)
python -m bench.bench_standard --size large          # large sizes, batch policy (15 min, 0.1% gap)
```

**Machine:** 4 vCPU (Intel Xeon @ 2.3 GHz), 15 GB RAM, in a shared cloud container. That is well below the reference
sizing in B9 (16 vCPU, 64 GB per worker), so production timings should be lower.

## Standard sizes: target P95 ≤ 60 s (NFR-T-01)

Three repeats per module.

| Module | Standard size (B10) | Median | P95 | Solver result | Peak memory |
| --- | --- | --- | --- | --- | --- |
| M1 buffer | 25 participants, 96 × 15-min buckets | 0.3 s | 0.9 s | Monte Carlo, 10,000 paths | 0.3 GB |
| M1 schedule | 5,000 queued payments, 96 × 15-min buckets | 14.8 s | 17.5 s | MILP, gap 0.04% | 0.8 GB |
| M1 outage reroute | 275 demand segments, 10 channels, 48 h | 5.9 s | 6.2 s | LP optimal, plus 10,000-path MC and DES | 0.8 GB |
| M1 system heat map | 25 participants, correlated paths | 0.4 s | 1.5 s | — | 0.8 GB |
| M2 allocation | 5,000 applications, 30 sectors | 12.5 s | 13.0 s | MILP, gap < 0.001% | 0.8 GB |
| M3 triage | 10,000 alerts, 50 analysts | 19.8 s | 20.4 s | CP-SAT optimal within 1% | 1.5 GB |
| M4 schedule | 60 institutions, 12 months, 15 teams | 5.7 s | 5.7 s | CP-SAT optimal | 1.5 GB |
| Studio credit stress | 10,000 paths, 25 banks | 0.07 s | 0.07 s | — | |
| Studio contagion | 25 banks | 0.02 s | 0.02 s | — | |
| Studio deposit run | 10,000 paths, 25 banks | 0.05 s | 0.05 s | — | |

All ten meet the target. Invariant checks passed on every run. Peak memory is the benchmark process's high-water
mark so far, so it accumulates down the table.

## Large sizes: target ≤ 15 min, best solution and gap reported (NFR-T-02)

| Module | Large size (B10) | Time | Solver result |
| --- | --- | --- | --- |
| M1 schedule | 50,000 queued payments, 96 × 15-min buckets | 179 s | MILP, gap 0.009% |
| M2 allocation | 50,000 applications | 290 s | MILP, gap < 0.001% |
| M3 triage | 100,000 alerts, 300 analysts | 842 s | CP-SAT feasible, gap 4.5%; all 3,138 mandatory alerts covered; peak 6.5 GB |
| M4 schedule | 300 institutions, 12 months, 60 teams | 212 s | CP-SAT, gap 0.03% |
| Studio credit stress | 100,000 paths, 25 banks | 0.6 s | — |

All five meet the target. M3 stops at its time budget with a feasible plan and reports its 4.5% gap, as NFR-T-02
allows. The batch gap target of 0.1% would need more cores or a commercial solver at this size.

## What the benchmark found, and what changed

The benchmark surfaced six problems, all now fixed.

1. **Grouping could make mandatory coverage infeasible.** At 10,000 alerts, grouping linked alerts into cases welded
   mandatory alerts to optional ones. That concentrated forced work on the few analysts holding every needed skill
   and language. The mandatory alerts alone solved in half a second, and max-flow showed the capacity was there.
   *Fix:* if grouping makes the plan infeasible, cases holding a mandatory alert are split and the model is
   re-solved. The result lists the relaxed cases.
2. **Too many variables.** Analysts can work only a fraction of a large backlog.
   *Fix:* the model keeps every mandatory case, plus the optional cases with the best value per hour until they
   cover 3× the available analyst-hours. The number pruned is reported. The standard case went from 69 s (time
   limit hit, 1.8% gap) to 30 s (optimal within 1%), with a better plan.
3. **Minutes spent proving obvious infeasibility.**
   *Fix:* when mandatory work exceeds every analyst-hour, QARAR escalates from arithmetic. The first large run had
   spent 339 s proving it with the solver.
4. **Out of memory at 100,000 alerts.** CP-SAT's memory grows with model size and search time; a 229k-variable model
   exhausted the 15 GB host.
   *Fix:* each case keeps a deterministic, evenly spread subset of eligible analysts (analysts with the same skills
   are interchangeable). The subset size adapts so the model stays near 100k variables. Very large models use 2
   workers, and CP-SAT has a memory cap (`QARAR_SOLVER_MAX_MEMORY_MB`).
5. **No plan found in time, reported as "infeasible".** A cold-started large model found no plan within its budget,
   and the result wrongly said infeasible.
   *Fix:* that case is now reported as `timed_out`, which never claims infeasibility. Above 50k variables, a greedy
   plan (mandatory cases first, most constrained first) is given to CP-SAT as a warm start. On mid-size models the
   hint measured about 2× slower, so it is off there.
6. **Over budget by 55 s.** The solver had the whole time limit, and post-processing came on top.
   *Fix:* the time limit is now a budget for the whole run. The orchestrator sets a deadline, and solvers get only
   what remains, minus a reserve (8% of the limit) for reporting. Eligibility checking, which ran per alert inside
   that reporting step, is now computed per distinct skill/language requirement: 100,000 × 300 takes 0.8 s.
