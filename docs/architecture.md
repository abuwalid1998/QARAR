# QARAR architecture (v1.0.0 development baseline)

The specification (Part B) describes 14 containerised services. This baseline implements them as a
**modular monolith**: one Python package per service boundary, each owning its own tables and talking to
the others only through service functions or the public REST API. Every package can be lifted into its
own container without changing its interface.

```mermaid
flowchart TB
  subgraph Experience
    WEB["qarar-web (TS-01)<br/>React 18 + i18next + ECharts, RTL"]
    AST["assistant-svc (TS-13)<br/>classify → retrieve → plan → tools → verify"]
  end
  GW["/api/v1 (TS-02 role)<br/>FastAPI, RFC 9457, Idempotency-Key, RBAC/ABAC"]
  subgraph Orchestration
    ORC["run-orchestrator (TS-10)<br/>snapshot → forecast → optimize → simulate → explain"]
    SCN["scenario-svc (TS-09)"]
    DEC["decision-svc (TS-11)<br/>maker–checker, 1–3 levels"]
  end
  subgraph Compute
    FC["forecast-svc (TS-06)<br/>LightGBM quantile, logistic PD, LightGBM AML + SHAP"]
    OPT["optimize-svc (TS-07)<br/>Pyomo + HiGHS, OR-Tools CP-SAT"]
    SIM["simulate-svc (TS-08)<br/>Monte Carlo, Eisenberg–Noe, DebtRank, SimPy"]
  end
  subgraph Data
    ING["ingest-svc (TS-03)<br/>CSV/XLSX/JSON/ISO 20022, HMAC pseudonyms"]
    DQ["dq-svc (TS-04)"]
    SNAP["snapshot store (TS-05)<br/>SHA-256 keyed"]
    REG["model-registry"]
  end
  AUD["audit-svc (TS-12)<br/>hash-chained, append-only"]
  RPT["report-svc (TS-14)<br/>DOCX / HTML packs, XLSX / CSV"]
  WEB --> GW
  AST -- "user's own token" --> GW
  GW --> SCN & ORC & DEC & RPT & REG & ING
  ORC --> DQ --> SNAP
  ORC --> FC & OPT & SIM
  ORC --> DEC
  ING --> DQ
  GW -.-> AUD
  ORC -.-> AUD
  DEC -.-> AUD
```

## Service map

| Spec ID | Service | Package | v1.0.0-dev implementation | Production target (spec) |
| --- | --- | --- | --- | --- |
| TS-01 | qarar-web | `frontend/` | React 18, TypeScript, i18next, ECharts, full RTL, Arabic-Indic digits | same |
| TS-02 | qarar-gateway | `qarar/api`, `qarar/core/security.py`, `qarar/core/oidc.py` | FastAPI router; Keycloak OIDC JWT validation (JWKS), MFA step-up; RBAC + institution ABAC; dev tokens in DEV | Kong/Envoy in front; OPA for policy |
| TS-03 | ingest-svc | `qarar/data/ingest.py`, `qarar/data/connectors.py` | CSV, XLSX, JSON, ISO 20022 pacs.008/009, camt.053; read-only SQL extracts and REST pulls; HMAC-SHA-256 pseudonyms; lineage | + Dagster, Kafka micro-batches |
| TS-04 | dq-svc | `qarar/data/quality.py` | completeness, validity, uniqueness, reconciliation, timeliness; quarantine; blocks runs | Great Expectations |
| TS-05 | data platform | `qarar/core/db.py`, `qarar/data/snapshot.py` | SQLAlchemy (SQLite dev / PostgreSQL 16), canonical-JSON snapshots keyed by SHA-256 | + TimescaleDB, MinIO Parquet, dbt |
| TS-06 | forecast-svc | `qarar/forecast/` | M1 LightGBM quantile + seasonal-naive challenger; M2 logistic PD + LGD; M3 LightGBM + isotonic + TreeSHAP; M4 CAMELS+IT score | + MLflow tracking |
| TS-07 | optimize-svc | `qarar/optimize/` | All B3 formulations; HiGHS via Pyomo (duals), CP-SAT; time limits and MIP gaps per mode | Gurobi drop-in via Pyomo |
| TS-08 | simulate-svc | `qarar/simulate/engines.py` | Vasicek MC, deposit-run MC, Eisenberg–Noe, DebtRank, SimPy DES, reverse stress | + Ray for parallel paths |
| TS-09 | scenario-svc | `qarar/scenarios/` | typed shock library (JSON Schema), versions, governed library | same |
| TS-10 | run-orchestrator | `qarar/runs/service.py` | bounded thread pool, staged runs, SSE progress, replay | Temporal workflows |
| TS-11 | decision-svc | `qarar/decisions/service.py` | maker–checker 1–3 levels, SoD, override justification | same |
| TS-12 | audit-svc | `qarar/audit/service.py`, `qarar/audit/anchors.py` | hash chain, ORM-level append-only guard, verification; signed daily anchors on WORM storage (read-only files or S3 Object Lock) | same |
| TS-13 | assistant-svc | `qarar/assistant/` | intent graph, BM25 RAG (AR/EN), API tools with user token, numeric verifier, optional local LLM | LangGraph + vLLM + pgvector + reranker |
| TS-14 | report-svc | `qarar/reports/service.py` | bilingual PDF (WeasyPrint, bundled Arabic font), DOCX and HTML decision packs; XLSX/CSV | same |
| — | notify-svc | `qarar/notify/service.py` | in-app notifications, role fan-out, e-mail outbox + SMTP sender | same |
| — | scheduler | `qarar/scheduling/service.py`, `qarar/core/calendar.py` | recurring runs on the business calendar (Hijri/Gregorian holidays), fired as the owner; daily system jobs (model monitoring 06:15, audit anchor 23:55) | Temporal schedules |
| — | model-registry | `qarar/registry/` | inventory, validation, promotion; monitoring cycle with alerts and auto-demotion; resolves the implementation each run must use | + MLflow tracking |

## Run lifecycle

1. `POST /api/v1/runs` validates the problem, resolves the scenario, and checks that every model the module
   needs has a **production** version in the registry (GOV-04). It returns `202` with a `run_id`.
2. A worker builds the inputs, runs data-quality rules (critical failures block the run), and freezes the
   snapshot. Its SHA-256 becomes part of the run record.
3. The module handler forecasts, optimizes and simulates. Invariant checks run on every result, for
   example "no mandatory alert dropped" or "no channel over capacity".
4. The results digest (SHA-256 of results without timings) is stored. `POST /runs/{id}/replay` re-executes
   the run, and `/reproducibility` confirms the digests match (NFR-T-10).
5. A draft recommendation is created. Only its maker can submit it, and only approvers other than the maker
   can decide it, one level per person.

## Deployment shape

`deploy/helm/qarar` runs two Deployments from one image. The `api` Deployment (N replicas, `QARAR_SCHEDULER=off`)
serves the UI and the API and executes interactive runs. The `scheduler` Deployment (exactly one pod,
`Recreate` strategy) fires schedules and sends e-mail. Both mount the same snapshot volume. Every pod runs
non-root with a read-only root filesystem, and a default-deny NetworkPolicy permits only DNS, PostgreSQL, the
IdP and, when configured, SMTP and the in-cluster LLM.

## Concurrency notes

* HiGHS uses a process-global task scheduler, so HiGHS solves are serialised in-process. CP-SAT, model
  building and Monte Carlo run in parallel. In deployment, solver workers scale out as separate processes.
* CP-SAT uses `interleave_search` so multi-worker solves are deterministic.
* In SQLite development mode, sessions are serialised by a process lock. PostgreSQL needs no such lock;
  audit appends there take a transaction-scoped advisory lock, so the hash chain never forks.
