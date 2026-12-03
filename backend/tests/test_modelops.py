"""ModelOps monitoring + auto-demotion (B8), registry-driven model choice (GOV-04), WORM audit anchors (GOV-06)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from qarar.audit import anchors
from qarar.audit import service as audit
from qarar.core import config
from qarar.core.db import AuditEvent, ModelVersion, session_scope
from qarar.registry import monitoring
from qarar.scheduling import service as scheduling

from .conftest import H, wait_run


def _status(model_id: str) -> dict[str, str]:
    with session_scope() as s:
        return {m.version: m.status for m in s.execute(select(ModelVersion).where(ModelVersion.model_id == model_id)).scalars()}


def _buffer_model(client, user="amal.analyst", shadow=False) -> str:
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.buffer"}, "monte_carlo_paths": 200, "shadow": shadow},
                    headers=H(user))
    st = wait_run(client, r.json()["run_id"], user)
    return client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H(user)).json()["results"]["forecast"]["model"]


def test_production_and_shadow_use_registry_models(client):
    assert _buffer_model(client) == "lgbm_quantile"
    assert _buffer_model(client, shadow=True) == "seasonal_naive"  # validated challenger runs in shadow


def test_red_reading_auto_demotes_to_fallback_then_revalidation_restores(client):
    red = {"m1.flow_forecast": lambda s: [{"metric": "Weighted MAPE (rolling)", "value": 0.4, "amber": 0.15, "red": 0.25, "status": "red"}]}
    with session_scope() as s:
        out = monitoring.run_cycle(s, checks=red)
    assert out[0]["action"] == {"demoted": "m1.flow_forecast@1.0.0", "promoted_fallback": "m1.flow_forecast@0.9.0"}
    assert _status("m1.flow_forecast") == {"1.0.0": "suspended", "0.9.0": "production"}
    assert _buffer_model(client) == "seasonal_naive"  # the module follows the registry immediately
    notes = client.get("/api/v1/notifications", headers=H("yusuf.validator")).json()["items"]
    assert any("auto-demoted" in n["title_en"] for n in notes)
    # a suspended version cannot be promoted until it is validated again
    assert client.post("/api/v1/models/m1.flow_forecast/versions/1.0.0/promote", headers=H("yusuf.validator")).status_code == 409
    client.post("/api/v1/models/m1.flow_forecast/versions/1.0.0/validate", json={"outcome": "approve", "report": {"note": "re-trained"}},
                headers=H("yusuf.validator"))
    client.post("/api/v1/models/m1.flow_forecast/versions/1.0.0/promote", headers=H("yusuf.validator"))
    assert _status("m1.flow_forecast")["1.0.0"] == "production"
    assert _buffer_model(client) == "lgbm_quantile"
    with session_scope() as s:
        hist = s.get(ModelVersion, ("m1.flow_forecast", "1.0.0")).metrics["history"]
        assert hist[-1]["status"] == "red"


def test_red_without_fallback_alerts_only(client):
    red = {"m4.risk_score": lambda s: [{"metric": "x", "value": 1, "amber": 0, "red": 0.5, "status": "red"}]}
    with session_scope() as s:
        out = monitoring.run_cycle(s, checks=red)
    assert out[0]["action"]["demoted"] is None and _status("m4.risk_score")["1.0.0"] == "production"


def test_monitoring_endpoints(client):
    rows = client.get("/api/v1/models/monitoring", headers=H("amal.analyst")).json()
    assert {r["model"] for r in rows} >= {"m1.flow_forecast", "optimizers", "assistant.config"}
    assert client.post("/api/v1/models/monitoring/run", headers=H("amal.analyst")).status_code == 403


def test_worm_anchor_detects_consistent_chain_rewrite(client):
    with session_scope() as s:
        doc = anchors.export(s, day="2026-12-01")
    assert doc["signature"] and doc["events"] > 0
    assert client.get("/api/v1/audit/anchors", headers=H("lina.auditor")).json()["valid"]
    # A sophisticated attacker edits an old event AND recomputes every later hash so the chain itself stays valid.
    with session_scope() as s:
        rows = list(s.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars())
        original_actor = rows[1].actor
    def rewrite(actor: str) -> None:
        with session_scope() as s:
            s.execute(text("UPDATE audit_event SET actor=:a WHERE seq=:q"), {"a": actor, "q": rows[1].seq})
            prev = audit.GENESIS
            for ev in s.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
                actor_now = actor if ev.seq == rows[1].seq else ev.actor
                h = audit._event_hash(prev, audit._ts(ev.ts), actor_now, ev.action, ev.entity_type, ev.entity_id, ev.payload)
                s.execute(text("UPDATE audit_event SET prev_hash=:p, hash=:h WHERE seq=:q"), {"p": prev, "h": h, "q": ev.seq})
                prev = h
            s.expire_all()
    rewrite("mallory")
    try:
        assert client.get("/api/v1/audit/verify", headers=H("lina.auditor")).json()["valid"]  # chain alone is fooled
        v = client.get("/api/v1/audit/anchors", headers=H("lina.auditor")).json()
        assert not v["valid"] and v["anchors"][0]["chain_matches"] is False  # the WORM anchor is not
    finally:
        rewrite(original_actor)
    assert client.get("/api/v1/audit/anchors", headers=H("lina.auditor")).json()["valid"]


def test_anchor_to_s3_object_lock(client, monkeypatch):
    calls = []

    class FakeS3:
        def put_object(self, **kw):
            calls.append(kw)

    monkeypatch.setenv("QARAR_WORM_S3_BUCKET", "qarar-audit")
    config.get_settings.cache_clear()
    monkeypatch.setattr(anchors, "_s3_client", FakeS3())
    try:
        with session_scope() as s:
            anchors.export(s, day="2026-12-02")
        kw = calls[0]
        assert kw["Bucket"] == "qarar-audit" and kw["ObjectLockMode"] == "COMPLIANCE"
        assert kw["ObjectLockRetainUntilDate"] > datetime.now(UTC) + timedelta(days=3600)
    finally:
        monkeypatch.delenv("QARAR_WORM_S3_BUCKET")
        config.get_settings.cache_clear()


def test_system_jobs_run_once_per_day(client):
    late = datetime(2026, 12, 3, 22, 0, tzinfo=UTC)  # 00:00 local next day in Asia/Hebron -> nothing due before 06:15
    first = scheduling.system_jobs(datetime(2026, 12, 4, 4, 30, tzinfo=UTC))  # 06:30 local: monitoring due, anchor not
    assert "model_monitoring" in first and "audit_anchor" not in first
    assert scheduling.system_jobs(datetime(2026, 12, 4, 5, 0, tzinfo=UTC)) == {}  # already ran today
    forced = scheduling.system_jobs(late, force="audit_anchor")
    assert forced["audit_anchor"]["events"] > 0
