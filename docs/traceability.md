# Requirements traceability: v1.0.0 development baseline

Status key: **Done** = implemented and covered by tests, **Partial** = implemented with a documented
simplification, **Planned** = not yet started. Must (M) requirements come first in each group.

## Platform core

| ID | P | Status | Where | Notes |
| --- | --- | --- | --- | --- |
| BR-CORE-01 | M | Partial | `data/ingest.py`, `POST /datasets/{source}/loads` | Files (CSV, XLSX, JSON, ISO 20022). DB connectors and REST pulls are planned. |
| BR-CORE-02 | M | Partial | `data/ingest.py` | Field-level lineage stored per load. Full canonical schema mapping is planned. |
| BR-CORE-03 | M | Done | `data/quality.py`, `runs/service.py` | Critical failures quarantine loads and block runs. |
| BR-CORE-04 | M | Done | `POST /problems`, `/runs`, `/runs/{id}/replay` | Problems are persisted, snapshot hashed, re-runnable. |
| BR-CORE-05 | M | Done | `runs/modules.py` FORM_SPECS, `ModuleRunner.tsx` | Limits edited in forms, no code. |
| BR-CORE-06 | M | Done | `optimize/common.py`, `m2_credit.py` | Binding constraints, duals (LP), 10% relaxation re-solves (MILP). |
| BR-CORE-07 | M | Done | `decisions/service.py` | 1–3 levels per module. |
| BR-CORE-08 | M | Done | `decisions/service.py` | Amend/reject need ≥10-character justification; overrides stored. |
| BR-CORE-09 | M | Done | `audit/service.py`, `/audit/lineage/{rec}` | Hash-chained; tamper test in suite. |
| BR-CORE-10 | M | Partial | `core/security.py`, `api/routes.py` | RBAC + institution ABAC. OPA and Keycloak OIDC are planned. |
| BR-CORE-11 | M | Done | `frontend/src/i18n`, `format.ts` | Full AR/EN, RTL, Arabic-Indic digits. |
| BR-CORE-12 | S | Partial | `format.ts` | Hijri date shown next to Gregorian; business-day calendar planned. |
| BR-CORE-13 | S | Partial | `GET /notifications` | In-app; e-mail adapter planned. |
| BR-CORE-14 | C | Planned | | Python model SDK. |

## Scenario & Stress Studio

| ID | P | Status | Where |
| --- | --- | --- | --- |
| BR-SCN-01 | M | Done | `scenarios/schema.py` (deposit run, payment spike, outage, PD/LGD, macro, failure) |
| BR-SCN-02 | M | Done | Monte Carlo with user-set paths (default 10,000), P50/P95/P99 |
| BR-SCN-03 | M | Done | Eisenberg–Noe + DebtRank, ordered affected list |
| BR-SCN-04 | M | Done | `POST /runs/compare` (2–4 runs, deltas) |
| BR-SCN-05 | M | Done | Scenario shocks feed M1/M2 inputs (`runs/modules.py`) |
| BR-SCN-06 | S | Done | `STUDIO.reverse_stress` bisection |
| BR-SCN-07 | S | Done | Draft → confirmed → approved library with owner, maker–checker |

## Modules

| ID | P | Status | Notes |
| --- | --- | --- | --- |
| BR-LPR-01 | M | Partial | Hourly P10/P50/P90 for the next day; 15-minute buckets and 5-day horizon planned. |
| BR-LPR-02 | M | Done | B3.1(a). |
| BR-LPR-03 | M | Done | B3.1(b) MILP vs FIFO baseline. |
| BR-LPR-04 | M | Done | B3.1(c) LP with capacity duals; critical volume never unrouted. |
| BR-LPR-05 | M | Done | Unroutable volume + minimum extra capacity LP. |
| BR-LPR-06 | S | Done | BCBS 248 indicators from the same forecast. |
| BR-LPR-07 | S | Planned | System-wide liquidity heat map. |
| BR-LPR-08 | C | Planned | Central-bank intraday credit recommendation. |
| BR-CPO-01 | M | Done | PD, LGD, EAD with reason codes (EN/AR). |
| BR-CPO-02/03 | M | Done | B3.2 MILP: budget, EL, sector, region, obligor (with existing exposure), RWA. |
| BR-CPO-04 | M | Done | Murabaha / Ijara profit-rate, Musharaka = venture return × PSR. |
| BR-CPO-05 | S | Done | ε-constraint efficient frontier. |
| BR-CPO-06 | S | Done | Minimum SME share. |
| BR-CPO-07 | C | Done | `locked` loans fixed when re-optimising. |
| BR-AML-01 | M | Done | Calibrated LightGBM, TreeSHAP reason codes. |
| BR-AML-02/03 | M | Done | CP-SAT; infeasible-by-design with shortfall report, never drops mandatory alerts. |
| BR-AML-04 | M | Done | Skill, language, conflict-of-interest eligibility. Workload balance comes through capacity. |
| BR-AML-05 | M | Done | Urgency weight rises toward SLA; SLA escalation list. |
| BR-AML-06/07 | S | Planned | Linked-alert case grouping; quality tracking. |
| BR-SUP-01 | M | Done | CAMELS + IT composite, early-warning probability. |
| BR-SUP-02/03 | M | Done | CP-SAT calendar, mandatory windows, skills, no-overlap team capacity. |
| BR-SUP-04 | S | Done | `previous_plan` + change penalty μ + frozen months. |
| BR-SUP-05 | S | Done | Full vs targeted scope with risk areas. |
| BR-SUP-06 | C | Planned | Document AI. |

## Assistant, reporting, governance

| ID | Status | Notes |
| --- | --- | --- |
| BR-AST-01 | Done | Tools call `/api/v1` with the user's token; role-based tool allow-list. |
| BR-AST-02 | Done | Verifier removes any sentence with a number no tool returned; run IDs cited. |
| BR-AST-03 | Partial | BM25 over chunked circulars with metadata. Dense retrieval and reranker planned. |
| BR-AST-04 | Done | Draft memo → DOCX decision pack. |
| BR-AST-05 | Done | No approve/submit/promote tools; refusal intent. |
| BR-AST-06 | Done | Deterministic template engine by default; optional local OpenAI-compatible endpoint (vLLM). |
| BR-AST-07 | Done | Plain-language what-if → draft scenario → user confirms → run. |
| BR-RPT-01 | Partial | DOCX + print-ready HTML. WeasyPrint PDF planned. |
| BR-RPT-02 | Done | Overview with live KPIs and open approvals. |
| BR-RPT-03 | Done | XLSX and CSV export, audited. |
| BR-RPT-04 | Planned | Scheduled reports. |
| BR-RPT-05 | Partial | The read-only REST API is usable by BI tools. |
| GOV-01…06 | Done | Approver gate, separate services, explainability, validated-models-only, local inference, hash-chained audit. |
| NFR-T-10 | Done | Replay digest test. |
| NFR-T-11 | Done | `/audit/lineage/{rec}` in one call. |
| NFR-T-15 | Done | 88% line coverage; golden-solution tests per formulation. |
