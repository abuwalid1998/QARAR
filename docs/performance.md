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

| Module | Standard size (B10) | Median | P95 | Solver result |
| --- | --- | --- | --- | --- |
| M1 buffer | 25 participants, 96 × 15-min buckets | 0.3 s | 1.0 s | Monte Carlo, 10,000 paths |
| M1 schedule | 5,000 queued payments, 96 × 15-min buckets | 15.2 s | 15.5 s | MILP, gap 0.04% |
| M1 outage reroute | 275 demand segments, 10 channels, 48 h | 4.6 s | 4.6 s | LP optimal, plus 10,000-path MC and DES |
| M1 system heat map | 25 participants, correlated paths | 0.3 s | 1.2 s | — |
| M2 allocation | 5,000 applications, 30 sectors | 11.0 s | 11.4 s | MILP, gap < 0.001% |
| M3 triage | 10,000 alerts, 50 analysts | 29.7 s | 30.7 s | CP-SAT optimal within 1% |
| M4 schedule | 60 institutions, 12 months, 15 teams | 5.2 s | 5.6 s | CP-SAT optimal |
| Studio credit stress | 10,000 paths, 25 banks | 0.06 s | 0.07 s | — |
| Studio contagion | 25 banks | 0.01 s | 0.01 s | — |
| Studio deposit run | 10,000 paths, 25 banks | 0.06 s | 0.06 s | — |

All ten meet the target. Invariant checks passed on every run.

## Large sizes: target ≤ 15 min, best solution and gap reported (NFR-T-02)

| Module | Large size (B10) | Time | Solver result |
| --- | --- | --- | --- |
| M1 schedule | 50,000 queued payments, 96 × 15-min buckets | 179 s | MILP, gap 0.009% |
| M2 allocation | 50,000 applications | 290 s | MILP, gap < 0.001% |
| M3 triage | 100,000 alerts, 300 analysts | see below | |
| M4 schedule | 300 institutions, 12 months, 60 teams | 212 s | CP-SAT, gap 0.03% |
| Studio credit stress | 100,000 paths, 25 banks | 0.6 s | — |

## What the benchmark found, and what changed

The first standard-size run of **M3 at 10,000 alerts** came back *infeasible* after grouping linked alerts into cases.
The mandatory alerts alone solved in half a second; max-flow showed the capacity was there. The cause: grouping welded
mandatory alerts to optional ones, which concentrated forced work on the few analysts holding every needed skill and
language. Three changes followed:

1. **Mandatory first.** If grouping makes the plan infeasible, cases that hold a mandatory alert are split and the
   model is re-solved. The result lists which cases were relaxed. Grouping is a convenience; mandatory coverage is
   a rule.
2. **Candidate pruning.** Analysts can work only a fraction of a large backlog. The model keeps every mandatory case,
   plus the optional cases with the best value per hour until they cover 3× the available analyst-hours. The number
   pruned is reported. This took the standard case from 69 s (time limit hit, 1.8% gap) to about 30 s
   (optimal within 1%), and the plan's expected value went up.
3. **Fast escalation.** When mandatory work exceeds every analyst-hour, QARAR escalates from arithmetic instead of
   spending minutes proving infeasibility with the solver. The first large run took 339 s to reach the same answer.

For the 100,000-alert case, CP-SAT copies the model into each worker, so a model with ~1.5 M assignment variables ran
the machine out of memory. Two further changes:

* Each case keeps a deterministic, evenly spread subset of at most 24 eligible analysts. Analysts with the same
  skills are interchangeable.
* Very large models use 2 solver workers instead of 4.
