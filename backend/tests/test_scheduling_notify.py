"""Business calendar, schedules and notifications (BR-CORE-12, BR-RPT-04, BR-CORE-13)."""

from datetime import UTC, date, datetime

import pytest

from qarar.core import calendar as cal
from qarar.core import config
from qarar.core.db import EmailOutbox, Schedule, session_scope
from qarar.notify import service as notify
from qarar.scheduling import service as scheduling

from .conftest import H, wait_run


def _sch(**kw) -> Schedule:
    base = dict(id="t", name="t", module="M1.buffer", parameters={}, frequency="daily", at_time="07:00", weekday=None,
                day_of_month=None, business_days_only=True, send_report=False, recipients=[], owner="amal.analyst",
                owner_roles=["analyst"], owner_institutions=["*"], enabled=True)
    base.update(kw)
    return Schedule(**base)


def test_weekend_and_hijri_holidays(client):
    with session_scope() as s:
        assert not cal.is_business_day(s, date(2026, 12, 4))   # Friday
        assert not cal.is_business_day(s, date(2026, 12, 5))   # Saturday
        assert cal.is_business_day(s, date(2026, 12, 6))       # Sunday
        assert not cal.is_business_day(s, date(2026, 12, 25))  # Christmas Day (seeded)
    eid = [h for h in cal.holidays_for_year(2027) if h[1].startswith("Eid al-Fitr")]
    assert eid[0][0] == date(2027, 3, 9) and len(eid) == 3     # 1 Shawwal 1448, three days
    assert cal.hijri(date(2026, 12, 2))["iso"] == "1448-06-22"


def test_daily_schedule_skips_weekend(client):
    with session_scope() as s:
        # Thursday 3 Dec 2026, 08:00 local -> next daily 07:00 business day is Sunday 6 Dec
        after = datetime(2026, 12, 3, 8, 0, tzinfo=cal.tz())
        nxt = scheduling.compute_next(s, _sch(), after).astimezone(cal.tz())
        assert (nxt.date(), nxt.hour, nxt.minute) == (date(2026, 12, 6), 7, 0)


def test_monthly_first_business_day_rolls_past_holiday(client):
    with session_scope() as s:
        cal.seed_year(s, 2027)
        after = datetime(2026, 12, 15, tzinfo=cal.tz())
        nxt = scheduling.compute_next(s, _sch(frequency="monthly", day_of_month=0, at_time="08:00"), after).astimezone(cal.tz())
        # 1 Jan 2027 is a holiday (Friday too); 2 Jan is Saturday -> Sunday 3 Jan
        assert nxt.date() == date(2027, 1, 3)


def test_weekly_schedule(client):
    with session_scope() as s:
        after = datetime(2026, 12, 2, 12, 0, tzinfo=cal.tz())  # Wednesday
        nxt = scheduling.compute_next(s, _sch(frequency="weekly", weekday=0, at_time="09:00"), after).astimezone(cal.tz())
        assert nxt.date() == date(2026, 12, 7) and nxt.hour == 9


def test_default_schedules_seeded(client):
    rows = client.get("/api/v1/schedules", headers=H("amal.analyst")).json()
    names = {r["name"] for r in rows}
    assert "Daily intraday buffer (UC-02)" in names and all(r["next_run_at"] for r in rows if r["enabled"])
    uc01 = next(r for r in rows if r["module"] == "M1.outage_reroute")
    assert uc01["scenario_ref"]


def test_tick_fires_as_owner_and_notifies_recipients(client):
    body = {"name": "Test buffer schedule", "module": "M1.buffer", "frequency": "daily", "at_time": "07:00",
            "recipients": ["amal.analyst", "role:approver"], "send_report": True, "parameters": {"rule_based_buffer": 1.0}}
    sch = client.post("/api/v1/schedules", json=body, headers=H("amal.analyst")).json()
    with session_scope() as s:
        s.get(Schedule, sch["id"]).next_run_at = datetime(2000, 1, 1, tzinfo=UTC)
        others = [x for x in s.query(Schedule).all() if x.id != sch["id"]]
        for o in others:
            o.enabled = False
    started = scheduling.tick()
    assert len(started) == 1
    run = wait_run(client, started[0], "amal.analyst")
    assert run["status"] == "succeeded" and run["created_by"] == "amal.analyst" and run["mode"] == "batch"
    after = client.get("/api/v1/schedules", headers=H("amal.analyst")).json()
    me = next(x for x in after if x["id"] == sch["id"])
    assert me["last_run_id"] == started[0] and me["next_run_at"] > "2026"
    sara = client.get("/api/v1/notifications", headers=H("sara.approver")).json()
    kinds = {n["kind"] for n in sara["items"]}
    assert "report_ready" in kinds
    assert "threshold_breach" in kinds  # rule buffer of 1.0m is far too small -> breach alert
    with session_scope() as s:
        mails = s.query(EmailOutbox).filter(EmailOutbox.attachment_run_id == started[0]).all()
        assert {m.to_addr for m in mails} >= {"sara.approver@qarar.invalid", "khaled.cro@qarar.invalid"}


def test_schedule_owner_controls(client):
    sch = client.post("/api/v1/schedules", json={"name": "Owner test", "module": "M4.schedule", "frequency": "monthly",
                                                 "day_of_month": 0, "enabled": False}, headers=H("omar.overseer")).json()
    assert sch["next_run_at"] is None
    assert client.patch(f"/api/v1/schedules/{sch['id']}", json={"enabled": True}, headers=H("amal.analyst")).status_code == 403
    on = client.patch(f"/api/v1/schedules/{sch['id']}", json={"enabled": True}, headers=H("omar.overseer")).json()
    assert on["enabled"] and on["next_run_at"]
    assert client.post("/api/v1/schedules", json={"name": "bad", "module": "M1.buffer", "frequency": "weekly"},
                       headers=H("omar.overseer")).status_code == 422  # weekly needs a weekday
    assert client.delete(f"/api/v1/schedules/{sch['id']}", headers=H("omar.overseer")).status_code == 204


def test_approval_request_and_decision_notifications(client):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.buffer"}, "monte_carlo_paths": 200}, headers=H("omar.overseer"))
    rid = wait_run(client, r.json()["run_id"])["run_id"]
    rec = client.get(f"/api/v1/runs/{rid}/results", headers=H("omar.overseer")).json()["recommendation_id"]
    client.post(f"/api/v1/recommendations/{rec}/submit", headers=H("omar.overseer"))
    khaled = client.get("/api/v1/notifications?unread=true", headers=H("khaled.cro")).json()
    assert any(n["kind"] == "approval_request" and n["data"]["recommendation_id"] == rec for n in khaled["items"])
    omar_before = client.get("/api/v1/notifications", headers=H("omar.overseer")).json()["items"]
    assert not any(n["kind"] == "approval_request" for n in omar_before)  # the maker is not asked
    client.post(f"/api/v1/recommendations/{rec}/decision", json={"decision": "approve"}, headers=H("khaled.cro"))
    omar = client.get("/api/v1/notifications", headers=H("omar.overseer")).json()
    assert any(n["kind"] == "decision" and n["data"]["status"] == "approved" for n in omar["items"])
    assert client.post("/api/v1/notifications/read", json={}, headers=H("omar.overseer")).json()["marked"] >= 1
    assert client.get("/api/v1/notifications", headers=H("omar.overseer")).json()["unread"] == 0


def test_smtp_sender_delivers_outbox(client, monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert host == "smtp.internal"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setenv("QARAR_SMTP_HOST", "smtp.internal")
    config.get_settings.cache_clear()
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    try:
        with session_scope() as s:
            notify.notify(s, ["lina.auditor"], "threshold_breach", "Test alert", "تنبيه تجريبي")
        n = notify.send_pending(max_batch=500)
        assert n >= 1 and any(m["To"] == "lina.auditor@qarar.invalid" for m in sent)
        with session_scope() as s:
            assert s.query(EmailOutbox).filter(EmailOutbox.to_addr == "lina.auditor@qarar.invalid",
                                               EmailOutbox.status == "sent").count() >= 1
    finally:
        monkeypatch.delenv("QARAR_SMTP_HOST")
        config.get_settings.cache_clear()


def test_calendar_api(client):
    m = client.get("/api/v1/calendar?year=2027&month=3", headers=H("amal.analyst")).json()
    eid = [d for d in m["days"] if d["holiday"] and d["holiday"]["en"].startswith("Eid al-Fitr")]
    assert len(eid) == 3 and eid[0]["hijri"]["month"] == 10
    assert client.post("/api/v1/calendar/holidays", json={"day": "2027-03-20", "name_en": "Bank holiday", "name_ar": "عطلة"},
                       headers=H("amal.analyst")).status_code == 403
    assert client.post("/api/v1/calendar/holidays", json={"day": "2027-03-20", "name_en": "Bank holiday", "name_ar": "عطلة"},
                       headers=H("admin")).status_code == 201
    with session_scope() as s:
        assert not cal.is_business_day(s, date(2027, 3, 20))


@pytest.mark.parametrize("module,kpis,expect", [
    ("M3.triage", [{"key": "escalations", "value": 3}], True),
    ("M3.triage", [{"key": "escalations", "value": 0}], False),
    ("M1.outage_reroute", [{"key": "priority_routable", "value": 90.0}], True),
])
def test_breach_rules(module, kpis, expect):
    from qarar.runs.service import breaches
    assert bool(breaches(module, "succeeded", {"kpis": kpis, "invariants": {"passed": True}})) is expect
