"""Golden-solution tests (B11): each formulation on a small hand-solved instance with a known optimum."""

import numpy as np
import pandas as pd
import pytest

from qarar.optimize import m1_liquidity as m1
from qarar.optimize import m2_credit as m2
from qarar.optimize import m3_aml as m3
from qarar.optimize import m4_supervision as m4
from qarar.simulate import engines as sim


def test_minimum_buffer_is_quantile_of_peak_need():
    # 10 paths whose peak need L_s = 1..10. With alpha = 0.2 two paths may exceed B -> B* = 8.
    ncp = -np.arange(1, 11, dtype=float)[:, None] * np.array([[0.5, 1.0, 0.2]])
    r = m1.minimum_buffer(ncp, 0.2)
    assert r["buffer"] == 8.0
    assert r["breach_probability"] == pytest.approx(0.2)


def test_release_schedule_spreads_payments_to_cut_peak():
    # Two payments of 10 that may go in bucket 0 or 1; inflow 10 arrives in bucket 0 and in bucket 1.
    # FIFO (both at t=0): usage 20-10 = 10. Optimal: one per bucket -> peak usage 0.
    pay = pd.DataFrame({"payment_id": ["A", "B"], "value": [10.0, 10.0], "earliest": [0, 0], "deadline": [1, 1],
                        "priority": ["normal", "normal"]})
    r = m1.schedule_payments(pay, np.array([10.0, 10.0]), gamma=0.01)  # delay cost breaks the tie
    assert r["solve"]["status"] == "optimal"
    assert r["peak_usage"] == pytest.approx(0.0, abs=1e-6)
    assert r["baseline_peak_usage_fifo"] == pytest.approx(10.0)
    assert sorted(s["release_bucket"] for s in r["schedule"]) == [0, 1]


def _reroute_fixture(cap_b: float, allow_extra: bool = False):
    seg = pd.DataFrame([
        {"segment": "I1|instant_p2p|high", "institution_id": "I1", "payment_type": "instant_p2p", "priority": "high",
         "t": 0, "volume": 100.0, "avg_value_musd": 0.001},
        {"segment": "I1|instant_p2p|low", "institution_id": "I1", "payment_type": "instant_p2p", "priority": "low",
         "t": 0, "volume": 50.0, "avg_value_musd": 0.001},
    ])
    ch = pd.DataFrame([
        {"channel_id": "A", "type": "instant", "operator": "P-A", "capacity_per_hour": 200, "eligible_types": ["instant_p2p"]},
        {"channel_id": "B", "type": "instant", "operator": "P-B", "capacity_per_hour": cap_b, "eligible_types": ["instant_p2p"]},
    ])
    return m1.RerouteInputs(seg, ch, {"A": {0}}, lam=0.0, allow_extra_capacity=allow_extra, extra_capacity_unit_cost=1000.0)


def test_reroute_routes_high_priority_first_and_reports_dual():
    # A is down; B has capacity 120 for 150 demand: high (100) fully routed, 30 low unrouted.
    r = m1.reroute(_reroute_fixture(120))
    assert r["solve"]["status"] == "optimal"
    assert r["unrouted"]["by_priority"]["high"]["volume"] == pytest.approx(0.0)
    assert r["unrouted"]["by_priority"]["low"]["volume"] == pytest.approx(30.0)
    b = next(p for p in r["plan"] if p["channel_id"] == "B")
    # one more unit of B capacity saves one low-priority unrouted unit (weight 1)
    assert b["marginal_value_of_capacity"]["sum"] == pytest.approx(1.0)
    extra = m1.minimum_extra_capacity(_reroute_fixture(120))
    assert extra["total_extra_capacity_per_hour"] == pytest.approx(30.0)


def test_credit_milp_hand_solved():
    # Three applications, budget 10. Margins: A 0.05, B 0.04, C 0.10 (but C is too risky for EL limit).
    apps = pd.DataFrame({
        "application_id": ["A", "B", "C"], "amount_min": [2.0, 2.0, 5.0], "amount_max": [6.0, 6.0, 5.0],
        "rate_or_profit_rate": [0.10, 0.09, 0.30], "pd": [0.0, 0.0, 0.5], "lgd": [0.5, 0.5, 0.3],
        "product": ["term_loan", "murabaha", "term_loan"], "expected_venture_return": [np.nan] * 3,
        "profit_sharing_ratio": [np.nan] * 3, "sector": ["s1", "s2", "s3"], "region": ["r1", "r1", "r1"],
        "obligor_group": ["g1", "g2", "g3"], "sme": [True, False, False], "risk_weight": [1.0, 1.0, 1.0],
    })
    lim = m2.CreditLimits(budget=10, el_max=0.5, sector_cap=1.0, region_cap=None, single_obligor_limit=100, rwa_max=100,
                          sme_min_share=0.0, funding_cost=0.05)
    r = m2.optimize(apps, lim, {}, frontier_points=0)
    # C: margin 0.3-0.05-0.15=0.10 but EL 0.15*5=0.75 > 0.5 -> excluded. Fund A=6 (0.05) and B=4 (0.04): 0.46
    assert r["summary"]["expected_risk_adjusted_return"] == pytest.approx(0.46, abs=1e-6)
    alloc = {a["application_id"]: a["amount"] for a in r["allocation"]}
    assert alloc == {"A": pytest.approx(6.0), "B": pytest.approx(4.0)}
    assert {"budget"} <= {b["family"] for b in r["binding_constraints"]}


def test_musharaka_uses_profit_sharing_economics():
    from qarar.forecast.credit import effective_return
    df = pd.DataFrame({"product": ["musharaka", "murabaha"], "rate_or_profit_rate": [0.0, 0.08],
                       "expected_venture_return": [0.2, np.nan], "profit_sharing_ratio": [0.5, np.nan]})
    assert effective_return(df).tolist() == pytest.approx([0.10, 0.08])


def _alerts(mandatory=(True, False, False), effort=(2.0, 2.0, 2.0)):
    return pd.DataFrame({
        "alert_id": ["J1", "J2", "J3"], "customer_id": ["C1", "C2", "C3"], "mandatory_flag": list(mandatory),
        "p_suspicious": [0.1, 0.9, 0.5], "severity_value": [1.0, 1.0, 1.0], "sla_hours_left": [1000.0] * 3,
        "effort_hours": list(effort), "skill": ["sanctions", "wire", "wire"], "language": ["ar"] * 3,
        "scenario_code": ["SAN-01", "WIR-21", "WIR-21"], "age_hours": [1.0, 2.0, 3.0],
    })


def test_aml_triage_keeps_mandatory_then_best_value():
    an = pd.DataFrame({"analyst_id": ["K1"], "skills": [["sanctions", "wire"]], "languages": [["ar"]],
                       "capacity_hours": [4.0], "conflicts": [[]]})
    al = _alerts()
    r = m3.triage(al, an)
    sel = {a["alert_id"] for a in r["assignments"] if a["selected"]}
    assert sel == {"J1", "J2"}  # mandatory J1 despite low score, then the best of J2/J3
    assert m3.check_invariants(r, al, an) == []


def test_aml_infeasible_mandatory_reports_shortfall_and_never_drops():
    an = pd.DataFrame({"analyst_id": ["K1"], "skills": [["sanctions", "wire"]], "languages": [["ar"]],
                       "capacity_hours": [3.0], "conflicts": [[]]})
    r = m3.triage(_alerts(mandatory=(True, True, False)), an)
    assert r["solve"]["status"] == "infeasible"
    assert r["escalation"]["shortfall_hours"] == pytest.approx(1.0)
    assert "assignments" not in r


def test_aml_conflict_of_interest_excludes_analyst():
    an = pd.DataFrame({"analyst_id": ["K1", "K2"], "skills": [["sanctions", "wire"]] * 2, "languages": [["ar"]] * 2,
                       "capacity_hours": [8.0, 8.0], "conflicts": [["C1"], []]})
    r = m3.triage(_alerts(), an)
    j1 = next(a for a in r["assignments"] if a["alert_id"] == "J1")
    assert j1["analyst_id"] == "K2"


def test_supervision_plan_meets_mandatory_and_prefers_risk():
    insts = pd.DataFrame({
        "institution_id": ["B1", "B2", "B3"], "type": ["bank"] * 3, "risk_score": [90.0, 10.0, 50.0],
        "months_since_inspection": [23, 1, 1], "cycle_months": [24, 24, 24], "exam_days": [10, 10, 10],
        "required_skills": [[], [], []], "composite_rating": [4.0, 1.5, 3.0],
    })
    teams = pd.DataFrame({"team_id": ["T1"], "skills": [[]], "examiners": [1], "days_per_month": [10]})
    r = m4.plan(insts, teams, min_risk_discretionary=40, targeted_days_factor=1.0)
    cal = {c["institution_id"]: c for c in r["calendar"]}
    assert r["mandatory_met"]
    assert cal["B1"]["month"] in (0, 1, 2)  # overdue-soon: inside the catch-up window
    assert cal["B2"]["month"] is None  # low risk, no cycle due -> not inspected
    assert cal["B3"]["month"] is not None
    assert m4.check_invariants(r, insts, teams) == []


def test_eisenberg_noe_textbook_default():
    # A owes B 10; A has external assets 4 -> A pays 4, B receives 4.
    L = np.array([[0, 10.0], [0, 0]])
    r = sim.eisenberg_noe(L, np.array([4.0, 0.0]))
    assert r["clearing_vector"].tolist() == pytest.approx([4.0, 0.0])
    assert r["defaulted"].tolist() == [True, False]


def test_vasicek_downturn_raises_pd():
    pd_ = np.array([0.02])
    assert sim.vasicek_conditional_pd(pd_, np.array([0.12]), np.array([-2.0]))[0] > 0.02
    assert sim.vasicek_conditional_pd(pd_, np.array([0.12]), np.array([2.0]))[0] < 0.02


def test_reverse_stress_bisection_finds_threshold():
    r = sim.reverse_stress(lambda s: s ** 2, threshold=4.0, lo=0.0, hi=10.0, tol=1e-6)
    assert r["breaking_shock"] == pytest.approx(2.0, abs=1e-5)


def test_linked_alerts_form_one_case_worked_by_one_analyst():
    al = _alerts(mandatory=(False, False, False), effort=(1.0, 1.0, 1.0))
    al["customer_id"] = ["C1", "C2", "C3"]
    links = pd.DataFrame({"customer_a": ["C2"], "customer_b": ["C3"]})
    an = pd.DataFrame({"analyst_id": ["K1", "K2"], "skills": [["sanctions", "wire"]] * 2, "languages": [["ar"]] * 2,
                       "capacity_hours": [8.0, 8.0], "conflicts": [[], []]})
    r = m3.triage(al, an, links=links, case_efficiency=0.5)
    assert r["linked_cases"] == 1 and r["cases"][0]["alerts"] == ["J2", "J3"]
    assert r["cases"][0]["effort_hours"] == pytest.approx(1.0)  # 2 h of alerts x 0.5 shared-review efficiency
    rows = {a["alert_id"]: a for a in r["assignments"]}
    assert rows["J2"]["analyst_id"] == rows["J3"]["analyst_id"] is not None
    assert m3.check_invariants(r, al, an) == []


def test_case_conflict_applies_to_every_member():
    al = _alerts(mandatory=(False, False, False))
    al["customer_id"] = ["C1", "C2", "C3"]
    links = pd.DataFrame({"customer_a": ["C2"], "customer_b": ["C3"]})
    an = pd.DataFrame({"analyst_id": ["K1", "K2"], "skills": [["sanctions", "wire"]] * 2, "languages": [["ar"]] * 2,
                       "capacity_hours": [8.0, 8.0], "conflicts": [["C3"], []]})
    r = m3.triage(al, an, links=links)
    assert next(c for c in r["cases"])["analyst_id"] == "K2"  # K1 is conflicted with C3, so cannot take the C2-C3 case


def test_large_rings_split_to_fit_an_analyst():
    al = pd.DataFrame({"alert_id": [f"A{i}" for i in range(6)], "customer_id": ["C0"] * 6, "effort_hours": [3.0] * 6})
    cases = m3.build_cases(al, None, max_case_hours=7.0, efficiency=1.0)
    assert all(len(m) <= 2 for m in cases.values()) and sum(len(m) for m in cases.values()) == 6


def test_mandatory_alert_in_unstaffable_case_is_still_worked():
    """Regression: grouping a mandatory alert with an alert nobody can co-handle must not make it infeasible."""
    al = _alerts(mandatory=(True, False, False))
    al["customer_id"] = ["C1", "C2", "C3"]
    al["language"] = ["ar", "en", "ar"]  # the linked C1-C2 case would need an Arabic- and English-speaking analyst
    links = pd.DataFrame({"customer_a": ["C1"], "customer_b": ["C2"]})
    an = pd.DataFrame({"analyst_id": ["K1"], "skills": [["sanctions", "wire"]], "languages": [["ar"]],
                       "capacity_hours": [8.0], "conflicts": [[]]})
    r = m3.triage(al, an, links=links)
    assert r["solve"]["status"] == "optimal"
    assert next(a for a in r["assignments"] if a["alert_id"] == "J1")["analyst_id"] == "K1"
    assert m3.check_invariants(r, al, an) == []


def test_grouping_relaxed_when_it_would_block_mandatory_coverage():
    """J1 (mandatory, sanctions) and J2 (wire) share customer C1, so they form one 3.4 h case only K1 can take.
    J3 (mandatory, wire) also needs K1. Grouped, K1 would need 5.4 h > 3.5 h: infeasible. QARAR must split the
    mandatory case and still cover J1 and J3."""
    al = _alerts(mandatory=(True, False, True), effort=(2.0, 2.0, 2.0))
    al["customer_id"] = ["C1", "C1", "C3"]
    al["skill"] = ["sanctions", "wire", "wire"]
    an = pd.DataFrame({"analyst_id": ["K1", "K2"], "skills": [["sanctions", "wire"], ["sanctions"]], "languages": [["ar"]] * 2,
                       "capacity_hours": [3.5, 3.0], "conflicts": [[], []]})
    r = m3.triage(al, an, case_efficiency=0.85)
    assert r["solve"]["status"] == "optimal" and r["solve"]["first_attempt"]["status"] == "infeasible"
    assert r["grouping_relaxed_for_mandatory"] == ["CASE-J1"]
    who = {a["alert_id"]: a["analyst_id"] for a in r["assignments"]}
    assert who["J1"] == "K2" and who["J3"] == "K1"
    assert m3.check_invariants(r, al, an) == []


def test_intraday_credit_lp_hand_solved():
    from qarar.optimize import m1_credit
    part = pd.DataFrame({"institution_id": ["A", "B"], "need": [12.0, 9.0], "available": [10.0, 10.0], "weight": [1.0, 1.0]})
    hold = pd.DataFrame({"institution_id": ["A", "A"], "collateral": ["govt_bonds", "corporate_bonds"], "amount": [1.0, 10.0]})
    r = m1_credit.optimize(part, hold, m1_credit.CreditPolicy(system_cap=1.5))
    a = next(x for x in r["participants"] if x["institution_id"] == "A")
    # A needs 2.0 above its own liquidity. Collateral limits it: 1.0 govt bonds (0.97 after a 3% haircut) and
    # corporate bonds capped at 25% of the pledged pool, i.e. 1/3 of the govt bonds (0.85/3 after a 15% haircut).
    assert a["credit_line"] == pytest.approx(0.97 + 0.85 / 3, abs=1e-3)  # reported to 0.001
    assert a["uncovered"] == pytest.approx(2.0 - 0.97 - 0.85 / 3, abs=1e-3)
    assert a["collateral"]["corporate_bonds"] == pytest.approx(1 / 3, abs=1e-3)
    assert next(x for x in r["participants"] if x["institution_id"] == "B")["credit_line"] == 0  # no gap
    assert not r["system_cap_binding"]


def test_intraday_credit_system_cap_binds_with_positive_dual():
    from qarar.optimize import m1_credit
    part = pd.DataFrame({"institution_id": ["A"], "need": [12.0], "available": [10.0], "weight": [1.0]})
    hold = pd.DataFrame({"institution_id": ["A"], "collateral": ["cb_bills"], "amount": [5.0]})
    r = m1_credit.optimize(part, hold, m1_credit.CreditPolicy(system_cap=1.5))
    assert r["participants"][0]["credit_line"] == pytest.approx(1.5) and r["uncovered"] == pytest.approx(0.5)
    assert r["system_cap_binding"] and r["system_cap_dual"] == pytest.approx(1.0, rel=0.01)  # one more unit covers one unit of need


def test_capacity_precheck_escalates_without_solving():
    an = pd.DataFrame({"analyst_id": ["K1"], "skills": [["sanctions", "wire"]], "languages": [["ar"]],
                       "capacity_hours": [2.0], "conflicts": [[]]})
    r = m3.triage(_alerts(mandatory=(True, True, True)), an)  # 6 h of mandatory work, 2 h of capacity
    assert r["solve"]["solver"] == "capacity pre-check" and r["escalation"]["shortfall_hours"] == pytest.approx(4.0)


def test_short_budget_never_reports_false_infeasibility():
    """A solver that runs out of time without a plan must say so, not claim the problem is infeasible."""
    from qarar.data import synthetic as sy
    from qarar.forecast import aml as fa
    from qarar.optimize.common import SolverPolicy
    al = fa.score(sy.aml_alerts(600, seed=3))
    r = m3.triage(al, sy.analysts(10), links=sy.transaction_links(al, seed=3), policy=SolverPolicy(0.001, 0.01), warm_start=True)
    assert r["solve"]["status"] in ("feasible", "optimal", "timed_out")
    if r["solve"]["status"] == "timed_out":
        assert r["escalation"]["timed_out"]
    else:
        assert m3.check_invariants(r, al, sy.analysts(10)) == []
