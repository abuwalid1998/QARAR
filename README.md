<p align="center">
  <img src="docs/banner.svg" alt="QARAR — Predict. Optimize. Decide." width="100%">
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-0F5257?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/API-FastAPI%20%C2%B7%20OpenAPI%203.1-0F5257">
  <img alt="Solvers" src="https://img.shields.io/badge/solvers-HiGHS%20%C2%B7%20OR--Tools%20CP--SAT-D9A21B">
  <img alt="React" src="https://img.shields.io/badge/UI-React%2018%20%C2%B7%20Arabic%20%2F%20English%20RTL-0F5257?logo=react&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-97%20passing%20%C2%B7%2090%25%20coverage-2E7A4E">
  <img alt="Deployment" src="https://img.shields.io/badge/deploy-Helm%20%C2%B7%20on--prem%20%C2%B7%20air--gapped-15232D">
  <img alt="Identity" src="https://img.shields.io/badge/identity-OIDC%20%C2%B7%20PKCE%20%C2%B7%20MFA-15232D">
</p>

**QARAR** (قرار, *decision*) is a decision intelligence platform for banks and banking regulators. AI forecasts
what is likely to happen, Operational Research computes the best response within regulatory and operational
limits, simulation stress-tests that response, and a **named human approves every decision**.

```mermaid
flowchart LR
  P["🔮 Predict<br/><sub>validated ML forecasts</sub>"] --> O["🧮 Optimize<br/><sub>LP · MILP · CP-SAT</sub>"]
  O --> S["🎲 Simulate<br/><sub>Monte Carlo · contagion · DES</sub>"]
  S --> R["🧾 Recommend<br/><sub>explained, cited, reproducible</sub>"]
  R --> A["✍️ Approve<br/><sub>maker–checker, audited</sub>"]
  style A fill:#D9A21B,color:#241a02,stroke:#D9A21B
  style P fill:#0F5257,color:#fff,stroke:#0F5257
  style O fill:#0F5257,color:#fff,stroke:#0F5257
  style S fill:#0F5257,color:#fff,stroke:#0F5257
  style R fill:#0F5257,color:#fff,stroke:#0F5257
```

> **QARAR recommends; people and existing systems act.** It never executes a payment, approves a loan, files a
> report or issues a supervisory action. The Assistant has no tool that could.

---

## Contents

[What ships](#what-ships) · [See it](#see-it) · [Quick start](#quick-start) · [The flagship drill (UC-01)](#the-flagship-drill-uc-01) · [Operations](#operations) ·
[The mathematics](#the-mathematics) · [Performance](#performance) · [Governance in code](#governance-in-code) · [The Assistant](#the-qarar-assistant) ·
[API](#api) · [Architecture](#architecture) · [Testing](#testing) · [Roadmap](#roadmap)

## What ships

Four decision modules and a shared stress studio run on one platform core. The figures below come from the
built-in **synthetic data generator**, so they show what the engines do. They are not pilot results.

| Module | Decision it optimizes | Engine | Result on synthetic data |
| --- | --- | --- | --- |
| **M1 Liquidity & Payment Resilience** | Intraday buffer, large-payment release schedule, rerouting when a payment provider fails, system-wide watch-list | LightGBM quantile forecast (15–60 min buckets, 1–5 business days) → Monte Carlo quantile buffer · release MILP · min-cost-flow LP with capacity duals · SimPy replay · correlated system heat map | Buffer **22% below** the rule-based level at ≤ 0.1% failure probability; peak usage **−14%** vs FIFO; **100%** of priority volume rerouted in a 48 h provider outage; heat map flags participants at risk across the system, and an intraday-credit LP sizes central-bank credit lines and collateral for them (6 → 0 at-risk participants) |
| **M2 Credit Portfolio Optimizer** | Which loans to fund and how much, under budget, expected loss, sector, region, single-obligor, RWA and SME limits | Logistic PD scorecard + LGD model → MILP + ε-constraint efficient frontier · Islamic profit-rate economics | **+68%** expected risk-adjusted return vs deal-by-deal funding at the same budget |
| **M3 AML Alert Triage** | Which alerts to work today and who works them | Calibrated LightGBM + TreeSHAP → linked alerts grouped into cases over the transaction network → CP-SAT selection & assignment (skills, language, conflicts, SLA urgency) | **+120%** expected true positives vs first-in-first-out; **every** mandatory alert kept. Back-test over 8 periods: **45%** of later-confirmed suspicious alerts worked in SLA vs **21%** FIFO (OBJ-5 target: +25%) |
| **M4 Supervisory Planning** | Which institutions to inspect, when, by which team | CAMELS + IT composite risk → CP-SAT calendar with mandatory cycles, skills and team no-overlap | **50%** of examiner days on the top-risk quartile (fixed-cycle baseline: 30%); all mandatory cycles met |
| **Scenario & Stress Studio** | "What if…?" for any module | Vasicek macro-to-credit MC · deposit-run MC · Eisenberg–Noe + DebtRank · reverse stress (bisection) | Shock library, governed scenarios, side-by-side comparison of up to 4 runs |

Two editions run from the same code, chosen with `QARAR_EDITION`:

* **Regulator Edition** (central banks, FIUs) adds the system heat map and supervision planning, and leaves out M2.
* **Bank Edition** includes M2 and leaves out M4 and the system heat map.
* `all` is the development build, with every module.

## See it

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/uc01-outage.png" alt="Provider-outage reroute result"><br><sub><b>UC-01.</b> 48-hour outage of provider X: the decision sentence, KPI ledger and channel utilisation after rerouting.</sub></td>
    <td width="50%"><img src="docs/screenshots/uc01-outage-ar.png" alt="Same result in Arabic"><br><sub>The same run in <b>Arabic</b>: right-to-left layout, Arabic-Indic digits, mirrored charts.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/assistant.png" alt="Assistant drafting and running a scenario"><br><sub>The <b>Assistant</b> drafts a scenario, waits for confirmation, runs it and cites the run behind every number.</sub></td>
    <td><img src="docs/screenshots/credit-frontier.png" alt="Credit efficient frontier"><br><sub><b>M2.</b> Efficient frontier of return vs expected loss; the committee picks the point.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/supervision.png" alt="Inspection calendar"><br><sub><b>M4.</b> 12-month risk-based inspection calendar with recommended scope.</sub></td>
    <td><img src="docs/screenshots/contagion.png" alt="Interbank contagion network"><br><sub><b>Studio.</b> Interbank contagion: Eisenberg–Noe clearing and DebtRank distress.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/heatmap.png" alt="System liquidity heat map"><br><sub><b>M1, Regulator Edition.</b> Intraday usage vs available liquidity for every participant and hour, with correlated stress.</sub></td>
    <td><img src="docs/screenshots/aml-backtest.png" alt="AML triage back-test"><br><sub><b>M3.</b> Triage-quality back-test: confirmed cases worked within SLA, hit rate and breaches vs first-in-first-out.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/intraday-credit.png" alt="Intraday credit and collateral"><br><sub><b>M1, Regulator Edition.</b> Intraday credit lines and collateral for participants at risk, with breach probability before and after.</sub></td>
    <td><img src="docs/screenshots/data.png" alt="Data loads and quality"><br><sub><b>Data.</b> File, SQL and REST loads; a load failing a critical quality rule is quarantined, with field-level lineage.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/schedules.png" alt="Schedules and business calendar"><br><sub><b>Schedules.</b> Recurring runs on business days, with a Gregorian/Hijri calendar and holidays.</sub></td>
    <td><img src="docs/screenshots/assistant.png" alt="Assistant"><br><sub>The Assistant cites the run behind every number.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/approvals.png" alt="Approvals inbox"><br><sub><b>Approvals.</b> Maker–checker inbox; amending or rejecting requires a written justification.</sub></td>
    <td><img src="docs/screenshots/audit.png" alt="Audit trail"><br><sub><b>Audit trail.</b> Append-only, hash-chained, verifiable in one click.</sub></td>
  </tr>
</table>

## Quick start

**With Docker** (API, UI and PostgreSQL 16):

```bash
docker compose up --build
```

Open <http://localhost:8000>. Pick a persona in the sidebar: overseer, analyst, approver, validator or auditor.

**With single sign-on:** `docker compose --profile sso up` adds Keycloak with the `qarar` realm (see
[`deploy/keycloak`](deploy/keycloak)). Set `QARAR_AUTH_MODE=oidc` and the issuer variables shown in
`docker-compose.yml`. Approvers must enrol OTP, because QARAR refuses approvals from tokens without a second
factor.

**On Kubernetes:** the Helm chart in [`deploy/helm`](deploy/helm) runs the API and a single scheduler pod, with
non-root read-only containers and a default-deny NetworkPolicy.

**For development:**

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
uvicorn qarar.main:app --reload --port 8000
```

```bash
cd frontend
npm ci
npm run dev
```

The UI is served at <http://localhost:5173> and proxies `/api` to the backend. Interactive API docs are at
<http://localhost:8000/api/docs>.

<details>
<summary><b>Configuration</b></summary>

| Variable | Default | Meaning |
| --- | --- | --- |
| `QARAR_DATABASE_URL` | `sqlite:///./var/qarar.db` | SQLAlchemy URL; use `postgresql+psycopg://…` in SIT and above |
| `QARAR_EDITION` | `regulator` | `regulator` or `bank` |
| `QARAR_AUTH_MODE` | `dev` | `dev` accepts `Bearer dev:<user>` tokens for the demo personas; `oidc` accepts only IdP-issued JWTs |
| `QARAR_OIDC_ISSUER` / `_AUDIENCE` / `_CLIENT_ID` | — / `qarar-api` / `qarar-web` | Keycloak realm, API audience and SPA client |
| `QARAR_OIDC_JWKS_URL` / `_JWKS_FILE` | issuer certs | In-network JWKS URL, or a static JWKS file for air-gapped sites |
| `QARAR_EDITION` | `all` | `regulator`, `bank` or `all` |
| `QARAR_TIMEZONE` / `QARAR_WEEKEND` / `QARAR_PAYMENT_HOURS` | `Asia/Hebron` / `4,5` / `08:00-15:00` | Business calendar (weekday 0 = Monday) |
| `QARAR_SCHEDULER` | `on` | Run schedules in this process. Exactly one replica should have it on |
| `QARAR_SMTP_HOST` / `_PORT` / `_FROM` | *(empty)* | The client's internal mail relay; empty means notifications stay in the outbox |
| `QARAR_SNAPSHOT_DIR` | `./var/snapshots` | Immutable input snapshots, keyed by SHA-256 |
| `QARAR_PSEUDONYM_KEY` | dev value | HMAC key for pseudonymising customer identifiers. Keep it in Vault/HSM |
| `QARAR_LLM_BASE_URL` | *(empty)* | Optional OpenAI-compatible endpoint of a **locally hosted** LLM (e.g. vLLM). Empty means the deterministic bilingual template engine |
| `QARAR_MAX_PARALLEL_RUNS` | `4` | Worker pool size; further runs queue |
| `QARAR_INTERACTIVE_TIME_LIMIT_S` / `QARAR_BATCH_TIME_LIMIT_S` | `60` / `900` | Solver policy (1% / 0.1% MIP gap) |

</details>

## The flagship drill (UC-01)

> *"Can the system absorb a 48-hour outage of provider X?"*

1. The overseer asks in Arabic or English. The Assistant drafts a scenario
   (`provider_outage: IPS-X, 48 h`) and **asks for confirmation**. Nothing runs yet.
2. On confirmation, QARAR freezes a data snapshot and checks that every model involved is validated and in
   production.
3. The reroute LP moves volume to surviving channels within capacity. Critical payments are never left
   unrouted.
4. A 10,000-path Monte Carlo stresses the plan with volume uncertainty, and a SimPy discrete-event replay checks
   queues.
5. QARAR reports:
   * disrupted volume and value
   * affected institutions in order
   * the reroute plan with the **shadow price of capacity** per channel
   * unroutable volume
   * the **minimum extra capacity** needed to clear it
6. The analyst submits the recommendation. The Head of Payment Systems approves it (MFA is enforced by the identity provider), and every step
   lands in the hash-chained audit log.

The same drill through the API:

```bash
curl -s -X POST localhost:8000/api/v1/runs \
  -H "Authorization: Bearer dev:omar.overseer" -H "Idempotency-Key: drill-001" \
  -H "Content-Type: application/json" \
  -d '{"problem": {"module": "M1.outage_reroute", "scenario_ref": "<scenario id>@v1",
                   "objective": {"lambda_operational_cost": 0.2},
                   "constraints": {"critical_priority_unrouted": 0, "allow_extra_capacity": true}},
       "mode": "interactive", "monte_carlo_paths": 10000, "seed": 20261202}'
```

## Operations

| Capability | What it does |
| --- | --- |
| **Schedules** (BR-RPT-04) | Daily, weekly or monthly runs at a local time. They can be limited to business days; weekly and monthly dates that fall on a holiday roll forward. Each run starts as its owner, with the owner's roles and data scope, and lands as a draft recommendation. Seeded: daily 07:00 buffer (UC-02), overnight AML queue (UC-03), weekly outage drill (UC-01), monthly supervision plan (UC-05). |
| **Business calendar** (BR-CORE-12) | Configurable weekend and payment-system hours. Gregorian and Umm al-Qura Hijri holidays are seeded each year, and the calendar office adjusts moon-sighting dates. |
| **Notifications** (BR-CORE-13) | Run finished, approval requested (to approvers, never the maker), decision taken, scheduled report ready, threshold breach. Shown in-app and e-mailed through the client's SMTP relay, with the decision pack attached. |
| **Decision packs** (BR-RPT-01) | PDF, DOCX and HTML, bilingual, watermarked with the user and time. The PDF embeds the bundled Arabic font, so it renders identically on air-gapped servers. |
| **Identity** (B7) | OIDC Authorization Code + PKCE through Keycloak. Tokens are validated against JWKS (asymmetric algorithms only). Roles and institution scope come from claims. Approvals require MFA. |
| **Data** (BR-CORE-01..03) | Files (CSV, XLSX, JSON, ISO 20022), read-only SQL extracts and REST GET pulls feed one pipeline: pseudonymise, run data-quality rules, record lineage. A load that fails a critical rule is quarantined. SQL connections are read-only, accept a single SELECT, and take their URL from a vault-provisioned variable. REST pulls are limited to allow-listed hosts. |
| **ModelOps** (B8) | A daily monitoring cycle checks every production model against its amber/red thresholds and alerts validators. On red, it demotes the model to its last validated version; the demoted version is suspended until re-validated. Modules always run the registry's production model, and the challenger in shadow runs. |
| **Audit anchors** (GOV-06) | Each night the audit chain's head hash is signed and written to WORM storage: read-only files, or S3 Object Lock in COMPLIANCE mode for 10 years. Verification catches even a chain rewritten consistently after anchoring. |
| **Supply chain** (B9) | CI produces CycloneDX SBOMs for Python, npm and the image, runs `helm lint`, smoke-tests the image, and fails on fixable critical vulnerabilities (Trivy). |

## The mathematics

Every formulation in Part B §B3 of the specification is implemented as written, and each has a golden-solution test on
a hand-solved instance.

<details>
<summary><b>M1 · provider-outage rerouting (LP, min-cost flow)</b></summary>

$$
\begin{aligned}
\min \quad & \sum_{k,t} w_k\, u_{k,t} + \lambda \sum_{k,c,t} \kappa_{k,c}\, y_{k,c,t} + \sum_c f_c\, \Delta_c \\
\text{s.t.} \quad & \textstyle\sum_c y_{k,c,t} + u_{k,t} = D_{k,t} \quad \forall k,t \\
& \textstyle\sum_k y_{k,c,t} \le (1 - o_{c,t})\, \mathrm{Cap}_{c,t} + \Delta_c \quad \forall c,t \\
& u_{k,t} = 0 \quad \forall k \in \text{critical priority}
\end{aligned}
$$

The duals of the capacity rows give the marginal value of one more unit of capacity on each channel.
</details>

<details>
<summary><b>M1 · minimum intraday buffer and release scheduling</b></summary>

$$
L_s = \max_t(-\mathrm{NCP}_{s,t}),\qquad B^{*} = \min\Big\{B : \tfrac{1}{S}\sum_s \mathbf 1[L_s > B] \le \alpha\Big\}
$$

The release MILP minimizes peak usage $U$ plus a delay cost. Each payment is released once in its window
$[e_p, d_p]$, and cumulative net usage stays at or below $U \le B_0 + C^{\text{intraday}}$.
</details>

<details>
<summary><b>M2 · credit allocation (MILP)</b></summary>

$$
\max \sum_i (r_i - \rho - \mathrm{PD}_i\mathrm{LGD}_i)\,a_i \quad\text{s.t.}\quad A^{\min}_i s_i \le a_i \le A^{\max}_i s_i,\;
\textstyle\sum a_i \le \text{Budget},\; \sum \mathrm{PD}_i\mathrm{LGD}_i a_i \le \mathrm{EL}^{\max},\; \dots
$$

The other constraints are sector and region shares, single-obligor limits including existing exposure, RWA, and a
minimum SME share. Murabaha and Ijara are priced by profit rate. Musharaka uses expected venture return × the
bank's profit-sharing ratio. The efficient frontier comes from the ε-constraint method on $\mathrm{EL}^{\max}$.
</details>

<details>
<summary><b>M3 · AML triage (CP-SAT)</b></summary>

$$
\max \sum_{j,k} p_j V_j \upsilon_j x_{j,k}\quad\text{s.t.}\quad \sum_k x_{j,k} = 1\ \forall j\in\mathcal M,\;
\sum_j h_j x_{j,k} \le H_k,\; x_{j,k}\le e_{j,k}
$$

If the mandatory alerts alone exceed capacity, the model is **infeasible by design**. QARAR then reports the
shortfall in analyst hours and escalates. It never drops a mandatory alert.
</details>

<details>
<summary><b>M4 · inspection calendar (CP-SAT) and Studio engines</b></summary>

Risk-discounted coverage $\sum R_b\,\delta_m\,y_{b,m,e}$ is maximised subject to:

* the mandatory-cycle windows
* skills
* team capacity, as no-overlap on-site occupancy

Re-planning adds $-\mu\sum|y - y^{\text{prev}}|$. That term is linear without auxiliary variables because
$y^{\text{prev}}$ is constant.

The Studio's interbank contagion uses the Eisenberg–Noe clearing vector
$p^{*} = \min(\bar p,\; \Pi^{\top}p^{*} + e)$ and DebtRank. Macro shocks shift the Vasicek systematic factor.
</details>

## Performance

Every module meets the spec on a 4 vCPU / 15 GB container, through the real orchestrator:

* **Standard sizes:** P95 ≤ 60 s. The slowest is AML triage at 10,000 alerts and 50 analysts: 20 s, optimal within 1%.
* **Large sizes:** ≤ 15 min. For example, 100,000 AML alerts take 842 s, with all 3,138 mandatory alerts covered, and 50,000 loan applications take 290 s.

The benchmark also exposed six problems, now fixed. Among them: AML case grouping could make mandatory coverage
infeasible at scale, a model that ran out of time was reported as infeasible, and the 100,000-alert model ran out
of memory. Details and full tables are in
[`docs/performance.md`](docs/performance.md); run the benchmark with `python -m bench.bench_standard`.

## Governance in code

The six governance principles in the specification are enforced by the platform itself, not by policy
documents:

| Principle | How QARAR enforces it |
| --- | --- |
| **GOV-01 Human authority** | Recommendations need a named approver signed in with MFA. The maker cannot approve their own work, and one person signs one level. Validators cannot approve business decisions. |
| **GOV-02 Prediction ≠ decision** | Forecast, optimization, simulation and decision code are separate packages with separate permissions. |
| **GOV-03 Explainability** | Every number traces to a snapshot hash, model versions, solver version and seed. Each optimization reports binding constraints, duals and 10%-relaxation costs. |
| **GOV-04 Validated models only** | A run is refused unless every model it needs has a production version. Only validators promote, and the previous version is kept for rollback. |
| **GOV-05 Data sovereignty** | Fonts and assets are bundled. The LLM is optional and local. Customer IDs are pseudonymised with HMAC-SHA-256 at ingestion. |
| **GOV-06 Auditability** | Append-only log in which each event stores the hash of the previous one. A tamper test proves that any edit breaks the chain. `/audit/lineage/{rec}` reconstructs a decision in one call. |

Reproducibility (NFR-T-10) is tested too. `POST /runs/{id}/replay` re-executes a run, and `/reproducibility`
confirms that the results digest is identical.

## The QARAR Assistant

A tool-calling orchestrator, **not an oracle**. It never produces a figure on its own.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> Classify
  Classify --> Refuse: approve / execute / bypass
  Classify --> Retrieve: policy question
  Classify --> DraftScenario: what-if
  DraftScenario --> [*]: user must confirm
  Classify --> CallTools: results / memo / data
  Retrieve --> Compose
  CallTools --> Compose
  Compose --> Verify
  Verify --> Respond: every number found in a tool result
  Verify --> Compose: regenerate (drop unsupported sentences)
  Respond --> [*]
```

* **Same API, same permissions.** Tools call `/api/v1` with the user's own token, and the available tools depend on
  the user's role.
* **Numeric faithfulness.** A verifier removes any sentence containing a number that no tool returned. Answers
  cite `[run:…]` and `[doc:…]`.
* **Bilingual RAG** over circulars and policies, chunked by article with issuer, number, date and status. The demo
  ships *fictional* sample circulars.
* **Local by default.** A deterministic bilingual template engine works offline. Set `QARAR_LLM_BASE_URL` to use a
  locally hosted open-weight model through vLLM; the verifier still gates its output.

## API

Everything is under `/api/v1` and described in OpenAPI 3.1 at `/api/v1/openapi.json`. Errors follow
**RFC 9457** (`application/problem+json`), and mutating calls honour **`Idempotency-Key`**.

| | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/datasets/{source}/loads` | Upload CSV / XLSX / JSON / ISO 20022; run data-quality rules; quarantine on critical failure |
| `POST` | `/scenarios` · `GET /scenarios/{id}/versions` | Versioned scenario library (draft → confirmed → approved) |
| `POST` | `/runs` → `202` | Start a run. Also `GET /runs/{id}`, `/results`, `/events` (SSE), `/replay`, `/export.xlsx` |
| `POST` | `/runs/compare` | Compare 2–4 runs KPI by KPI |
| `POST` | `/recommendations/{id}/submit` · `/decision` | Maker–checker workflow |
| `GET` | `/models` · `POST /models/{id}/versions/{v}/validate` · `/promote` | Model registry and validation |
| `POST` | `/assistant/sessions/{sid}/messages` | Ask the Assistant |
| `GET` | `/reports/{run}/decision-pack.docx` | Bilingual decision pack |
| `GET` | `/audit/events` · `/audit/verify` · `/audit/lineage/{rec}` | Audit trail |

## Architecture

The specification's 14 services are implemented as a **modular monolith**: one package per service boundary, so
each can be lifted into its own container later. See [`docs/architecture.md`](docs/architecture.md).

```
backend/qarar/
├── api/          REST /api/v1 (gateway role: auth, RFC 9457, idempotency)
├── core/         config, persistence, security (RBAC + ABAC), utilities
├── data/         ingest (ISO 20022, pseudonymisation), data quality, snapshots, synthetic data
├── forecast/     M1 quantile flows · M2 PD/LGD · M3 AML classifier · M4 risk scores
├── optimize/     M1 buffer / schedule / reroute · M2 MILP · M3 CP-SAT · M4 CP-SAT
├── simulate/     Monte Carlo, Vasicek, Eisenberg–Noe, DebtRank, SimPy DES, reverse stress
├── scenarios/    shock library, scenario versions, decision-problem schema
├── runs/         orchestrator + module handlers (forms, inputs, compute, invariants)
├── decisions/    maker–checker workflow
├── registry/     model inventory, validation and promotion
├── assistant/    intent graph, BM25 retrieval, verifier, sample corpus
├── reports/      PDF / DOCX / HTML decision packs (bundled Arabic font), XLSX / CSV export
├── scheduling/   recurring runs on the business calendar
├── notify/       in-app notifications, e-mail outbox and SMTP sender
└── audit/        hash-chained audit log
frontend/src/     React + TypeScript + i18next + ECharts (RTL-first), OIDC PKCE login
deploy/           Helm chart, Keycloak realm
```

## Testing

```bash
cd backend && pytest --cov=qarar
```

**97 tests, 90% line coverage.** The NFR-T-15 target is ≥ 80%, and CI enforces it.

| Level | What it proves |
| --- | --- |
| Golden-solution | Each formulation matches a hand-solved optimum: buffer quantile, release MILP, reroute LP and its duals, credit MILP, triage, calendar, Eisenberg–Noe |
| Invariant | No mandatory alert dropped, no channel over capacity, budget and limits respected. These checks run on every production run too |
| Sanity | A longer outage never reduces unrouted volume; more capacity or budget never worsens the objective; severer shocks give bigger losses; CP-SAT is deterministic |
| Integration | UC-01 end to end through the API: idempotency, SoD violations rejected, approval, DOCX/XLSX, lineage, replay digest |
| Governance | Validator-only promotion, ABAC scope, audit tamper detection, Assistant refusal, tool allow-list, verifier |
| Identity | Expired, wrong-audience, wrong-issuer, unknown-key and foreign-signature tokens; HS256 algorithm-confusion forgery; MFA step-up; dev tokens refused in OIDC mode |
| Operations | Calendar roll-forward over weekends and Hijri holidays, schedules fired as their owner, notification fan-out, SMTP delivery, PDF with embedded Arabic font, edition gating |

## Roadmap

| Release | Scope |
| --- | --- |
| **v1.0.0** *(in development)* | Remaining items in [`docs/traceability.md`](docs/traceability.md): OPA policy externalisation, Temporal workers, Parquet snapshots on MinIO, pgvector dense retrieval + reranker, Argo CD app and offline install bundle, cosign image signing, BR-SUP-06 document AI, BR-CORE-14 model SDK |
| **v1.1** | Financial Inclusion Planner, ATM / branch cash logistics |
| **v2.0** | Financial System Digital Twin (grown from the Studio), **SENTINEL** multi-agent early warning |

## Documentation

* [`docs/architecture.md`](docs/architecture.md): service map, run lifecycle, concurrency notes
* [`docs/traceability.md`](docs/traceability.md): every BR-/NFR- requirement with its implementation status
* [`docs/performance.md`](docs/performance.md): benchmark results at the specification's standard and large problem sizes

---

<p align="center"><sub>QARAR · قرار. Built for the people who sign the decision.<br>
All data in this repository is synthetic or fictional. Sample circulars are invented for demonstration and do not
represent any real authority.</sub></p>
