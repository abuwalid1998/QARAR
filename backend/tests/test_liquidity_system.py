"""BR-LPR-01 multi-day sub-hourly forecasts, BR-LPR-07 system heat map, edition gating."""

import numpy as np
import pytest

from qarar.core import config
from qarar.forecast import liquidity as fl

from .conftest import H, wait_run


def test_fifteen_minute_five_day_forecast_skips_weekend():
    fc = fl.forecast_participant("BANK01", buckets=96, horizon_days=5, weekend=(4, 5))
    assert fc.buckets == 96 and fc.bucket_minutes == 15 and len(fc.by_day) == 5
    days = [np.datetime64(d["date"]).astype(object) for d in fc.by_day]
    assert all(d.weekday() not in (4, 5) for d in days)
    for d in fc.by_day:
        for col in ("inflow", "outflow"):
            assert d[col][0.1].shape == (96,)
            assert np.all(d[col][0.1] <= d[col][0.5] + 1e-12) and np.all(d[col][0.5] <= d[col][0.9] + 1e-12)
    hourly = fl.forecast_participant("BANK01", buckets=24)
    # the same day's total outflow is of the same order at both resolutions
    assert 0.7 < fc.by_day[0]["outflow"][0.5].sum() / hourly.outflow[0.5].sum() < 1.3


def test_day_one_forecast_unchanged_by_horizon():
    a = fl.forecast_participant("BANK02", horizon_days=1)
    b = fl.forecast_participant("BANK02", horizon_days=4)
    assert np.allclose(a.outflow[0.5], b.outflow[0.5])


def test_buffer_run_with_horizon(client):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.buffer", "parameters": {"bucket_minutes": 30, "horizon_days": 3}},
                                          "monte_carlo_paths": 500}, headers=H("amal.analyst"))
    st = wait_run(client, r.json()["run_id"], "amal.analyst")
    res = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H("amal.analyst")).json()
    assert len(res["results"]["daily_buffers"]) == 3 and res["results"]["bucket_minutes"] == 30
    assert len(res["results"]["ncp_fan"]["50"]) == 48
    assert any(k["key"] == "max_buffer_horizon" for k in res["kpis"])


def test_system_heatmap_and_institution_scope(client):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.system_heatmap", "parameters": {"n_participants": 8}},
                                          "monte_carlo_paths": 500}, headers=H("omar.overseer"))
    st = wait_run(client, r.json()["run_id"])
    assert st["status"] == "succeeded", st
    res = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H("omar.overseer")).json()
    ps = res["results"]["participants"]
    assert len(ps) == 8 and len(ps[0]["heat"]) == 24
    assert all(0 <= p["breach_probability"] <= 1 for p in ps)
    # a BANK01-scoped user sees only its own row (ABAC, B7)
    scoped = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H("rami.bank01")).json()
    assert [p["institution_id"] for p in scoped["results"]["participants"]] == ["BANK01"]


@pytest.mark.parametrize("edition,blocked,allowed", [("bank", "M4.schedule", "M2.allocation"),
                                                     ("regulator", "M2.allocation", "M4.schedule")])
def test_edition_gating(client, monkeypatch, edition, blocked, allowed):
    monkeypatch.setenv("QARAR_EDITION", edition)
    config.get_settings.cache_clear()
    try:
        meta = client.get("/api/v1/meta").json()
        assert blocked not in meta["edition_modules"] and allowed in meta["edition_modules"]
        r = client.post("/api/v1/runs", json={"problem": {"module": blocked}}, headers=H("amal.analyst"))
        assert r.status_code == 403
    finally:
        monkeypatch.delenv("QARAR_EDITION")
        config.get_settings.cache_clear()


def test_intraday_credit_module(client, monkeypatch):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.intraday_credit", "parameters": {"n_participants": 8, "system_cap": 5}},
                                          "monte_carlo_paths": 800}, headers=H("omar.overseer"))
    st = wait_run(client, r.json()["run_id"])
    assert st["status"] == "succeeded", st
    res = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H("omar.overseer")).json()
    assert res["invariants"]["passed"]
    out = res["results"]
    assert out["total_credit"] <= 5 + 1e-6
    k = {x["key"]: x["value"] for x in res["kpis"]}
    assert k["at_risk_after"] <= k["at_risk_before"]
    for p in out["participants"]:
        assert p["breach_after"] <= p["breach_before"] + 1e-9
    monkeypatch.setenv("QARAR_EDITION", "bank")
    config.get_settings.cache_clear()
    try:
        assert client.post("/api/v1/runs", json={"problem": {"module": "M1.intraday_credit"}}, headers=H("omar.overseer")).status_code == 403
    finally:
        monkeypatch.delenv("QARAR_EDITION")
        config.get_settings.cache_clear()
