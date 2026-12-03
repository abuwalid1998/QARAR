"""Read-only SQL and REST connectors, shared load pipeline, data-load browsing (BR-CORE-01..03, C-4)."""

import json
import sqlite3

import httpx
import pytest

from qarar.data import connectors

from .conftest import H


@pytest.fixture()
def core_db(tmp_path, monkeypatch):
    path = tmp_path / "core.db"
    con = sqlite3.connect(path)
    con.execute("create table pay(payment_id text, amount real, priority text, channel_id text, customer_id text)")
    con.executemany("insert into pay values (?,?,?,?,?)", [("P1", 10.5, "high", "RTGS-1", "C001"), ("P2", 3.2, "normal", "ACH-1", "C002"),
                                                          ("P3", -1.0, "normal", "ACH-1", "C003")])
    con.commit()
    con.close()
    monkeypatch.setenv("QARAR_SOURCE_CORE_BANKING_URL", f"sqlite:///{path}")
    return path


@pytest.mark.parametrize("sql", ["delete from pay", "select 1; drop table pay", "update pay set amount=0",
                                 "with x as (select 1) insert into pay values (1)", "pragma table_info(pay)"])
def test_non_select_sql_is_rejected(sql):
    from qarar.core.errors import ProblemError
    with pytest.raises(ProblemError):
        connectors.validate_select(sql)


def test_select_with_keywords_in_strings_is_allowed():
    assert connectors.validate_select("select 'delete me' as note, replace(a, 'x', 'y') from t")


def test_sql_source_pull_is_read_only_and_quality_checked(client, core_db):
    r = client.post("/api/v1/datasets/sources", json={"name": "core_banking", "kind": "sql", "entity": "payment",
                                                      "config": {"query": "select * from pay"}}, headers=H("amal.analyst"))
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    load = client.post(f"/api/v1/datasets/sources/{sid}/pull", headers=H("amal.analyst")).json()
    assert load["rows"] == 3 and load["connector"] == "sql"
    assert load["status"] == "quarantined" and "PAY-V1" in load["critical_failures"]  # negative amount
    assert load["lineage"]["fields"]["customer_id"]["pseudonymised"]
    # the connection itself is read-only even if a write slipped past validation
    eng = connectors._readonly_engine(f"sqlite:///{core_db}")
    with pytest.raises(Exception):
        with eng.begin() as c:
            c.exec_driver_sql("delete from pay")
    loads = client.get("/api/v1/datasets/loads", headers=H("lina.auditor")).json()
    assert any(x["load_id"] == load["load_id"] for x in loads)


def test_sources_reject_secrets_and_require_steward(client):
    body = {"name": "bad_src", "kind": "rest", "entity": "payment", "config": {"url": "https://x.test", "token": "abc"}}
    assert client.post("/api/v1/datasets/sources", json=body, headers=H("amal.analyst")).status_code == 422
    assert client.post("/api/v1/datasets/sources", json={**body, "config": {"url": "https://x.test"}},
                       headers=H("omar.overseer")).status_code == 403


def test_rest_pull_allow_list_and_records_path(client, monkeypatch):
    payload = {"data": {"items": [{"payment_id": "R1", "amount": 5.0, "priority": "high", "channel_id": "IPS-X"},
                                  {"payment_id": "R2", "amount": 7.0, "priority": "low", "channel_id": "IPS-Y"}]}}
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=json.dumps(payload).encode(), headers={"content-type": "application/json"})

    monkeypatch.setattr(connectors, "_transport", httpx.MockTransport(handler))
    body = {"name": "ips_feed", "kind": "rest", "entity": "payment",
            "config": {"url": "https://ips.internal/api/payments", "records_path": "data.items"}}
    sid = client.post("/api/v1/datasets/sources", json=body, headers=H("amal.analyst")).json()["id"]
    blocked = client.post(f"/api/v1/datasets/sources/{sid}/pull", headers=H("amal.analyst"))
    assert blocked.status_code == 403 and not seen  # host not allow-listed: no request is made
    monkeypatch.setenv("QARAR_REST_ALLOWED_HOSTS", "ips.internal")
    load = client.post(f"/api/v1/datasets/sources/{sid}/pull", headers=H("amal.analyst")).json()
    assert load["rows"] == 2 and load["status"] == "accepted" and seen[0].method == "GET"


def test_missing_connection_is_reported_not_500(client, monkeypatch):
    monkeypatch.delenv("QARAR_SOURCE_LEDGER_URL", raising=False)
    sid = client.post("/api/v1/datasets/sources", json={"name": "ledger", "kind": "sql", "entity": "payment",
                                                        "config": {"query": "select 1"}}, headers=H("amal.analyst")).json()["id"]
    r = client.post(f"/api/v1/datasets/sources/{sid}/pull", headers=H("amal.analyst"))
    assert r.status_code == 422 and "QARAR_SOURCE_LEDGER_URL" in r.json()["detail"]
