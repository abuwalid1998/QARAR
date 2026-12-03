# Requirements traceability: v1.0.0 development baseline

Status key: **Done** = implemented and covered by tests, **Partial** = implemented with a documented
simplification, **Planned** = not yet started. Must (M) requirements come first in each group.

## Platform core

| ID | P | Status | Where | Notes |
| --- | --- | --- | --- | --- |
| BR-CORE-01 | M | Done | `data/ingest.py`, `data/connectors.py`, Data page | Files (CSV, XLSX, JSON, ISO 20022); read-only SQL extracts (single SELECT, read-only connection, vault-provisioned URL); REST GET pulls with a host allow-list. |
| BR-CORE-02 | M | Partial | `data/ingest.py` | Field-level lineage stored per load. Full canonical schema mapping is planned. |
| BR-CORE-03 | M | Done | `data/quality.py`, `runs/service.py` | Critical failures quarantine loads and block runs. |
| BR-CORE-04 | M | Done | `POST /problems`, `/runs`, `/runs/{id}/replay` | Problems are persisted, snapshot hashed, re-runnable. |
| BR-CORE-05 | M | Done | `runs/modules.py` FORM_SPECS, `ModuleRunner.tsx` | Limits edited in forms, no code. |
| BR-CORE-06 | M | Done | `optimize/common.py`, `m2_credit.py` | Binding constraints, duals (LP), 10% relaxation re-solves (MILP). |
| BR-CORE-07 | M | Done | `decisions/service.py` | 1–3 levels per module. |
| BR-CORE-08 | M | Done | `decisions/service.py` | Amend/reject need ≥10-character justification; overrides stored. |
| BR-CORE-09 | M | Done | `audit/service.py`, `/audit/lineage/{rec}` | Hash-chained; tamper test in suite. |
| BR-CORE-10 | M | Done | `core/security.py`, `core/oidc.py` | Keycloak OIDC (JWKS, MFA from `amr`/`acr`), RBAC + institution ABAC. Policies are enforced in code; externalising them to OPA is planned. |
| BR-CORE-11 | M | Done | `frontend/src/i18n`, `format.ts` | Full AR/EN, RTL, Arabic-Indic digits. |
| BR-CORE-12 | S | Done | `core/calendar.py`, `/calendar` | Configurable weekend and payment hours; Gregorian and Umm al-Qura Hijri holidays; Hijri dates in the UI. |
| BR-CORE-13 | S | Done | `notify/service.py` | Run completed, approval requests (never to the maker), decisions, scheduled reports, threshold breaches; SMTP outbox with attached packs. |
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
| BR-LPR-01 | M | Done | P10/P50/P90 in 15/30/60-minute buckets for 1–5 business days (recursive lags). |
| BR-LPR-02 | M | Done | B3.1(a). |
| BR-LPR-03 | M | Done | B3.1(b) MILP vs FIFO baseline. |
| BR-LPR-04 | M | Done | B3.1(c) LP with capacity duals; critical volume never unrouted. |
| BR-LPR-05 | M | Done | Unroutable volume + minimum extra capacity LP. |
| BR-LPR-06 | S | Done | BCBS 248 indicators from the same forecast. |
| BR-LPR-07 | S | Done | `M1.system_heatmap`: usage quantile vs available liquidity per participant and hour, correlated paths (Regulator Edition). |
| BR-LPR-08 | C | Done | `M1.intraday_credit`: LP over credit lines and collateral (haircuts, holdings, per-participant and system caps, pool concentration), with breach probability before and after. |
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
| BR-AML-06 | S | Done | Linked alerts grouped into cases via the transaction network; one analyst per case. |
| BR-AML-07 | S | Done | `M3.quality_backtest`: hit rate, false-positive rate, confirmed coverage in SLA, SLA breaches vs FIFO. |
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
| BR-RPT-01 | Done | PDF (WeasyPrint, bundled Arabic font), DOCX and HTML, watermarked. |
| BR-RPT-02 | Done | Overview with live KPIs and open approvals. |
| BR-RPT-03 | Done | XLSX and CSV export, audited. |
| BR-RPT-04 | Done | Daily/weekly/monthly schedules on business days; decision packs e-mailed to recipients. |
| BR-RPT-05 | Partial | The read-only REST API is usable by BI tools. |
| GOV-01…06 | Done | Approver gate, separate services, explainability, validated-models-only, local inference, hash-chained audit. |
| NFR-T-01 / 02 | Done | All modules within 60 s at standard size and 15 min at large size; see [performance.md](performance.md). |
| NFR-T-10 | Done | Replay digest test; deterministic CP-SAT. |
| B8 ModelOps | Done | Daily monitoring with stored history, validator alerts, auto-demotion to the last validated version; modules run the registry's production model. |
| GOV-06 anchors | Done | Signed daily head-hash anchors on WORM storage (read-only files or S3 Object Lock); verification detects consistent chain rewrites. |
| NFR-T-11 | Done | `/audit/lineage/{rec}` in one call. |
| NFR-T-15 | Done | 89% line coverage (73 tests); golden-solution tests per formulation. |
| Editions (§4) | Done | `QARAR_EDITION`: regulator (no M2), bank (no M4, no system heat map), all (development). |
| B9 deployment | Partial | Dockerfile, Compose, Helm chart (non-root, read-only, default-deny NetworkPolicy). Argo CD app and offline bundle planned. |
| B7 supply chain | Partial | CycloneDX SBOMs and a Trivy gate in CI. Image signing (cosign) needs a registry and is planned. |
