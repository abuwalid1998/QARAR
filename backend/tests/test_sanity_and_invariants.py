"""Sanity scenarios (B11): extreme inputs must move results in sensible directions."""

import numpy as np
import pytest

from qarar.data import synthetic as syn
from qarar.forecast import aml as f_aml
from qarar.forecast import credit as f_credit
from qarar.optimize import m1_liquidity as m1
from qarar.optimize import m2_credit as m2
from qarar.optimize import m3_aml as m3
from qarar.simulate import engines as sim


@pytest.fixture(scope="module")
def segments():
    return syn.demand_segments(4, horizon_h=12)


def _unrouted(seg, outage, haircut=1.0):
    ri = m1.RerouteInputs(seg, syn.channels(), outage, allow_extra_capacity=False, critical_unrouted_zero=False,
                          capacity_haircut=haircut)
    return m1.reroute(ri)["unrouted"]["volume"]


def test_longer_outage_never_reduces_unrouted(segments):
    a = _unrouted(segments, {"IPS-X": set(range(4)), "IPS-Y": set(range(4))})
    b = _unrouted(segments, {"IPS-X": set(range(12)), "IPS-Y": set(range(12))})
    assert b >= a - 1e-6


def test_more_capacity_never_worse(segments):
    out = {"IPS-X": set(range(12)), "IPS-Y": set(range(12))}
    tight = _unrouted(segments, out, haircut=0.5)
    loose = _unrouted(segments, out, haircut=1.0)
    assert loose <= tight + 1e-6


def test_bigger_budget_never_lowers_credit_return():
    apps = f_credit.score(syn.loan_applications(80, 20))
    exp = syn.obligor_exposures(apps)
    r1 = m2.optimize(apps, m2.CreditLimits(budget=10, el_max=5, rwa_max=100), exp, frontier_points=0)
    r2 = m2.optimize(apps, m2.CreditLimits(budget=20, el_max=5, rwa_max=100), exp, frontier_points=0)
    assert r2["summary"]["expected_risk_adjusted_return"] >= r1["summary"]["expected_risk_adjusted_return"] - 1e-6


def test_aml_more_capacity_more_value_and_all_mandatory_kept():
    al = f_aml.score(syn.aml_alerts(120))
    an = syn.analysts(8)
    r1 = m3.triage(al, an)
    an2 = an.copy()
    an2["capacity_hours"] *= 2
    r2 = m3.triage(al, an2)
    assert r2["expected_value"] >= r1["expected_value"] * 0.99  # within the 1% interactive gap
    assert m3.check_invariants(r1, al, an) == [] and m3.check_invariants(r2, al, an2) == []


def test_severer_macro_shock_bigger_losses():
    s = syn.banking_system(8)
    mild = sim.credit_loss_mc(s, paths=2000, seed=3, macro_shift=-0.5)["system"]["P99"]
    severe = sim.credit_loss_mc(s, paths=2000, seed=3, macro_shift=-2.0)["system"]["P99"]
    assert severe > mild


def test_monte_carlo_reproducible_with_seed():
    s = syn.banking_system(6)
    a = sim.credit_loss_mc(s, paths=1000, seed=42)
    b = sim.credit_loss_mc(s, paths=1000, seed=42)
    assert a["system"] == b["system"]


def test_contagion_more_failures_more_distress():
    s = syn.banking_system(10)
    one = sim.contagion(s, failed=["BANK01"])["system_debtrank"]
    two = sim.contagion(s, failed=["BANK01", "BANK02"])["system_debtrank"]
    assert two >= one


def test_lower_alpha_needs_bigger_buffer():
    rng = np.random.default_rng(0)
    paths = np.cumsum(rng.normal(0, 1, (5000, 24)), axis=1)
    assert m1.minimum_buffer(paths, 0.001)["buffer"] >= m1.minimum_buffer(paths, 0.05)["buffer"]


def test_cp_sat_triage_is_deterministic():
    """NFR-T-10: multi-worker CP-SAT must give identical results for identical inputs."""
    al = f_aml.score(syn.aml_alerts(150, seed=11))
    an = syn.analysts(10)
    a = m3.triage(al, an, seed=5)
    b = m3.triage(al, an, seed=5)
    assert [x["analyst_id"] for x in a["assignments"]] == [x["analyst_id"] for x in b["assignments"]]


def test_triage_quality_backtest_beats_fifo_and_keeps_mandatory():
    from qarar.optimize import m3_quality
    # reference size: tiny samples are dominated by noise (the optimizer must also spend hours on mandatory alerts)
    r = m3_quality.backtest(periods=2, n_alerts=150, n_analysts=8)
    s = r["summary"]
    assert s["optimizer"]["mandatory_coverage"] == 1.0
    assert s["optimizer"]["confirmed_coverage"] >= s["fifo"]["confirmed_coverage"]
    assert 0 <= s["optimizer"]["hit_rate"] <= 1 and s["optimizer"]["confirmed"] > 0


def test_solver_policy_deadline_caps_remaining_time():
    import time as _t
    from qarar.optimize.common import SolverPolicy
    p = SolverPolicy.for_mode("batch", 900, start=_t.perf_counter() - 880, reserve_s=10)  # 880 s already spent
    assert 9.0 <= p.remaining() <= 10.0  # 900 - 10 reserve - 880 = 10 s left
    assert SolverPolicy.for_mode("interactive").remaining() == 60.0  # no deadline -> plain time limit
    late = SolverPolicy.for_mode("interactive", 60, start=_t.perf_counter() - 600)
    assert late.remaining() == 5.0  # never below the floor
