"""Scenario and decision-problem schemas (TS-09, BR-SCN-01, BR-CORE-04).

Scenarios are built from a library of typed shocks. Each shock is a Pydantic model, so the API
validates them against JSON Schema and the UI can render forms from that schema (BR-CORE-05).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field


class DepositRun(BaseModel):
    type: Literal["deposit_run"] = "deposit_run"
    run_pct_by_segment: dict[str, float] = Field(
        default_factory=lambda: {"retail_less_stable": 15.0, "corporate": 20.0},
        description="Additional outflow over the horizon, % of balance, by deposit segment")
    horizon_days: int = Field(5, ge=1, le=30)


class PaymentSpike(BaseModel):
    type: Literal["payment_spike"] = "payment_spike"
    volume_multiplier: float = Field(1.3, ge=0.1, le=5.0)
    payment_types: list[str] = Field(default_factory=list, description="Empty = all payment types")


class ProviderOutage(BaseModel):
    type: Literal["provider_outage"] = "provider_outage"
    channel_ids: list[str] = Field(default_factory=lambda: ["IPS-X"])
    start_hour: int = Field(0, ge=0, le=167)
    duration_hours: int = Field(48, ge=1, le=168)
    surviving_capacity_haircut: float = Field(1.0, ge=0.1, le=1.0, description="Multiplier on remaining capacity")


class PdLgdShift(BaseModel):
    type: Literal["pd_lgd_shift"] = "pd_lgd_shift"
    pd_multiplier: float = Field(1.5, ge=0.1, le=10.0)
    lgd_add: float = Field(0.05, ge=-0.5, le=0.5)


class MacroShock(BaseModel):
    type: Literal["macro_shock"] = "macro_shock"
    gdp_pct: float = Field(-4.0, description="GDP growth shock, percentage points")
    unemployment_pp: float = Field(3.0)
    fiscal_arrears_pct: float = Field(30.0, description="Share of public-sector payments withheld, %")

    def systematic_factor_shift(self) -> float:
        """Map the macro shock to a shift of the Vasicek systematic factor (validated satellite model stub)."""
        return round(0.25 * self.gdp_pct - 0.12 * self.unemployment_pp - 0.01 * self.fiscal_arrears_pct, 4)


class InstitutionFailure(BaseModel):
    type: Literal["institution_failure"] = "institution_failure"
    institution_ids: list[str] = Field(default_factory=lambda: ["BANK01"])


Shock = Annotated[DepositRun | PaymentSpike | ProviderOutage | PdLgdShift | MacroShock | InstitutionFailure,
                  Field(discriminator="type")]


class ScenarioIn(BaseModel):
    name: str = Field(..., min_length=3, max_length=200)
    description: str = ""
    shocks: list[Shock] = Field(default_factory=list, max_length=12)
    review_date: str | None = None


class ScenarioOut(ScenarioIn):
    id: str
    version: int
    status: str
    owner: str
    created_at: str


MODULES = {
    "M1.buffer": "Minimum intraday liquidity buffer (Monte Carlo + BCBS 248)",
    "M1.schedule": "Payment release scheduling (MILP)",
    "M1.outage_reroute": "Provider-outage rerouting (LP, min-cost flow) + Monte Carlo + DES",
    "M1.system_heatmap": "System-wide intraday liquidity heat map across participants (Regulator Edition)",
    "M1.intraday_credit": "Central-bank intraday credit and collateral recommendation (LP, Regulator Edition)",
    "M2.allocation": "Credit portfolio allocation (MILP) + efficient frontier",
    "M3.triage": "AML alert selection & analyst assignment (CP-SAT)",
    "M3.quality_backtest": "AML triage quality back-test vs first-in-first-out (BR-AML-07)",
    "M4.schedule": "Risk-based inspection calendar (CP-SAT)",
    "STUDIO.credit_stress": "Macro-to-credit loss distribution (Vasicek Monte Carlo)",
    "STUDIO.deposit_run": "Deposit-run liquidity gap (Monte Carlo)",
    "STUDIO.contagion": "Interbank contagion (Eisenberg-Noe + DebtRank)",
    "STUDIO.reverse_stress": "Reverse stress test (bisection)",
}

ModuleKey = Literal["M1.buffer", "M1.schedule", "M1.outage_reroute", "M1.system_heatmap", "M1.intraday_credit", "M2.allocation", "M3.triage", "M3.quality_backtest",
                    "M4.schedule",
                    "STUDIO.credit_stress", "STUDIO.deposit_run", "STUDIO.contagion", "STUDIO.reverse_stress"]


class ProblemIn(BaseModel):
    module: ModuleKey
    scenario_ref: str | None = Field(None, description="'<scenario_id>@v<version>'")
    objective: dict[str, Any] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)


class RunIn(BaseModel):
    problem_id: str | None = None
    problem: ProblemIn | None = None
    mode: Literal["interactive", "batch"] = "interactive"
    time_limit_s: float | None = Field(None, gt=0, le=3600)
    monte_carlo_paths: int = Field(10_000, ge=100, le=200_000)
    seed: int = 20261202
    shadow: bool = Field(False, description="Run challenger models in shadow; never shown as a recommendation")


# Editions (BRD section 4): which modules each edition licenses. "all" is the development build.
EDITION_EXCLUDES: dict[str, set[str]] = {
    "regulator": {"M2.allocation"},
    "bank": {"M4.schedule", "M1.system_heatmap", "M1.intraday_credit"},
    "all": set(),
}


def modules_for(edition: str) -> list[str]:
    return [m for m in MODULES if m not in EDITION_EXCLUDES.get(edition, set())]


def parse_scenario_ref(ref: str) -> tuple[str, int | None]:
    if "@v" in ref:
        sid, v = ref.split("@v", 1)
        return sid, int(v)
    return ref, None
