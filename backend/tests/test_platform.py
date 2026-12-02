"""Integration tests through the public API: UC-01 end to end, governance, audit, data, Assistant."""

from pathlib import Path

from sqlalchemy import text

from qarar.assistant import verifier
from qarar.core import db

from .conftest import H, wait_run

PACS008 = b"""<?xml version="1.0"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08"><FIToFICstmrCdtTrf>
<GrpHdr><MsgId>M1</MsgId></GrpHdr>
<CdtTrfTxInf><PmtId><EndToEndId>E2E-1</EndToEndId></PmtId><PmtTpInf><InstrPrty>HIGH</InstrPrty></PmtTpInf>
<IntrBkSttlmAmt Ccy="USD">1500.25</IntrBkSttlmAmt><DbtrAgt><FinInstnId><BICFI>BANKAAAA</BICFI></FinInstnId></DbtrAgt>
<CdtrAgt><FinInstnId><BICFI>BANKBBBB</BICFI></FinInstnId></CdtrAgt><DbtrAcct><Id><IBAN>PS92PALS000000000400123456702</IBAN></Id></DbtrAcct>
</CdtTrfTxInf></FIToFICstmrCdtTrf></Document>"""


def _library_ref(client, name_part: str) -> str:
    sc = client.get("/api/v1/scenarios", headers=H("omar.overseer")).json()
    return next(s["ref"] for s in sc if name_part in s["name"])


def test_health_and_meta(client):
    assert client.get("/health").json()["status"] == "ok"
    m = client.get("/api/v1/meta").json()
    assert "M1.outage_reroute" in m["modules"] and m["forms"]["M2.allocation"]


def test_unauthenticated_is_rfc9457(client):
    r = client.get("/api/v1/runs")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["title"] == "Unauthorized"


def test_uc01_outage_end_to_end(client):
    ref = _library_ref(client, "Provider X outage")
    body = {"problem": {"module": "M1.outage_reroute", "scenario_ref": ref,
                        "objective": {"lambda_operational_cost": 0.2},
                        "constraints": {"critical_priority_unrouted": 0, "allow_extra_capacity": True}},
            "mode": "interactive", "time_limit_s": 60, "monte_carlo_paths": 2000, "seed": 20261202}
    r = client.post("/api/v1/runs", json=body, headers=H("omar.overseer", **{"Idempotency-Key": "uc01-a"}))
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    # idempotent replay of the same request returns the same run
    r2 = client.post("/api/v1/runs", json=body, headers=H("omar.overseer", **{"Idempotency-Key": "uc01-a"}))
    assert r2.json()["run_id"] == run_id and r2.headers.get("Idempotent-Replay") == "true"
    st = wait_run(client, run_id)
    assert st["status"] == "succeeded", st
    res = client.get(f"/api/v1/runs/{run_id}/results", headers=H("omar.overseer")).json()
    assert res["invariants"]["passed"]
    kpis = {k["key"]: k["value"] for k in res["kpis"]}
    assert kpis["priority_routable"] >= 95.0  # OBJ-3 pilot target on synthetic data
    assert res["results"]["monte_carlo"]["paths"] == 2000
    assert res["results"]["unrouted"]["by_priority"].get("critical", {}).get("volume", 0) == 0
    rec_id = res["recommendation_id"]

    # GOV-01 / SoD: maker submits; maker cannot approve; approver can; approver needs comment to amend
    assert client.post(f"/api/v1/recommendations/{rec_id}/decision", json={"decision": "approve"},
                       headers=H("omar.overseer")).status_code == 403
    assert client.post(f"/api/v1/recommendations/{rec_id}/submit", headers=H("amal.analyst")).status_code == 403
    assert client.post(f"/api/v1/recommendations/{rec_id}/submit", headers=H("omar.overseer")).json()["status"] == "pending"
    assert client.post(f"/api/v1/recommendations/{rec_id}/decision", json={"decision": "amend", "comment": "short"},
                       headers=H("sara.approver")).status_code == 422
    assert client.post(f"/api/v1/recommendations/{rec_id}/decision", json={"decision": "approve"},
                       headers=H("yusuf.validator")).status_code == 403
    d = client.post(f"/api/v1/recommendations/{rec_id}/decision", json={"decision": "approve", "comment": "Contingency plan approved"},
                    headers=H("sara.approver")).json()
    assert d["status"] == "approved" and d["approvals"][0]["approver"] == "sara.approver"

    # Reports and exports
    pack = client.get(f"/api/v1/reports/{run_id}/decision-pack.docx", headers=H("sara.approver"))
    assert pack.status_code == 200 and pack.content[:2] == b"PK"
    xl = client.get(f"/api/v1/runs/{run_id}/export.xlsx", headers=H("omar.overseer"))
    assert xl.status_code == 200 and xl.content[:2] == b"PK"
    assert b"channel_id" in client.get(f"/api/v1/runs/{run_id}/export.csv", headers=H("omar.overseer")).content

    # NFR-T-11 lineage in one call
    lin = client.get(f"/api/v1/audit/lineage/{rec_id}", headers=H("lina.auditor")).json()
    actions = [e["action"] for e in lin["audit_trail"]]
    assert "run.created" in actions and "recommendation.approve" in actions
    assert lin["run"]["snapshot_hash"] and lin["results_sha256"]

    # NFR-T-10 reproducibility
    rep = client.post(f"/api/v1/runs/{run_id}/replay", headers=H("omar.overseer")).json()
    wait_run(client, rep["run_id"])
    chk = client.get(f"/api/v1/runs/{rep['run_id']}/reproducibility", headers=H("omar.overseer")).json()
    assert chk["identical"] and chk["same_snapshot"]


def test_two_level_approval_for_credit(client):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M2.allocation", "parameters": {"n_applications": 120}},
                                          "monte_carlo_paths": 100}, headers=H("amal.analyst"))
    st = wait_run(client, r.json()["run_id"])
    assert st["status"] == "succeeded", st
    res = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H("amal.analyst")).json()
    rec = res["recommendation_id"]
    client.post(f"/api/v1/recommendations/{rec}/submit", headers=H("amal.analyst"))
    a1 = client.post(f"/api/v1/recommendations/{rec}/decision", json={"decision": "approve"}, headers=H("khaled.cro")).json()
    assert a1["status"] == "pending" and a1["levels_done"] == 1
    assert client.post(f"/api/v1/recommendations/{rec}/decision", json={"decision": "approve"},
                       headers=H("khaled.cro")).status_code == 403  # same person cannot sign two levels
    a2 = client.post(f"/api/v1/recommendations/{rec}/decision",
                     json={"decision": "amend", "comment": "Committee picks a lower-EL frontier point",
                           "override": {"el_max": 0.5}}, headers=H("sara.approver")).json()
    assert a2["status"] == "amended" and a2["approvals"][1]["override"] == {"el_max": 0.5}


def test_all_modules_run(client):
    for module, params in [("M1.buffer", {}), ("M1.schedule", {"n_payments": 20}), ("M3.triage", {"n_alerts": 100, "n_analysts": 8}),
                           ("M4.schedule", {"n_institutions": 30, "n_teams": 8}), ("STUDIO.credit_stress", {"n_banks": 10}),
                           ("STUDIO.deposit_run", {"n_banks": 10}), ("STUDIO.contagion", {"n_banks": 10}),
                           ("STUDIO.reverse_stress", {"n_banks": 8})]:
        r = client.post("/api/v1/runs", json={"problem": {"module": module, "parameters": params}, "monte_carlo_paths": 500},
                        headers=H("amal.analyst"))
        assert r.status_code == 202, r.text
        st = wait_run(client, r.json()["run_id"])
        assert st["status"] == "succeeded", (module, st)
        res = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=H("amal.analyst")).json()
        assert res["invariants"]["passed"], (module, res["invariants"])
        assert res["headline"]["en"] and res["headline"]["ar"]


def test_compare_runs(client):
    ids = []
    for shift in (-0.5, -2.0):
        r = client.post("/api/v1/runs", json={"problem": {"module": "STUDIO.credit_stress",
                                                          "parameters": {"n_banks": 6, "macro_shift": shift}},
                                              "monte_carlo_paths": 500}, headers=H("amal.analyst"))
        ids.append(wait_run(client, r.json()["run_id"])["run_id"])
    cmp = client.post("/api/v1/runs/compare", json={"run_ids": ids}, headers=H("amal.analyst")).json()
    p99 = next(k for k in cmp["kpis"] if k["key"] == "p99")
    assert p99["delta_vs_first"][1] > 0


def test_abac_scope_blocks_other_institution(client):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.buffer", "parameters": {"institution_id": "BANK02"}}},
                    headers=H("rami.bank01"))
    assert r.status_code == 403


def test_validated_models_only(client):
    # promote is validator-only; submitted versions must be validated first
    assert client.post("/api/v1/models/m3.aml_classifier/versions/1.1.0/promote", headers=H("amal.analyst")).status_code == 403
    assert client.post("/api/v1/models/m3.aml_classifier/versions/1.1.0/promote", headers=H("yusuf.validator")).status_code == 409
    v = client.post("/api/v1/models/m3.aml_classifier/versions/1.1.0/validate",
                    json={"outcome": "approve", "report": {"summary": "back-test ok"}}, headers=H("yusuf.validator"))
    assert v.json()["status"] == "validated"
    p = client.post("/api/v1/models/m3.aml_classifier/versions/1.1.0/promote", headers=H("yusuf.validator")).json()
    assert p["status"] == "production"
    models = {(m["model_id"], m["version"]): m["status"] for m in client.get("/api/v1/models", headers=H("amal.analyst")).json()}
    assert models[("m3.aml_classifier", "1.0.0")] == "validated"  # kept for rollback


def test_data_load_iso20022_pseudonymised(client):
    r = client.post("/api/v1/datasets/rtgs/loads", data={"entity": "payment"},
                    files={"file": ("pacs008.xml", PACS008, "application/xml")}, headers=H("amal.analyst"))
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["rows"] == 1 and out["lineage"]["fields"]["debtor_account"]["pseudonymised"]
    # missing amount column -> critical failure -> quarantined
    bad = client.post("/api/v1/datasets/core/loads", data={"entity": "payment"},
                      files={"file": ("p.csv", b"payment_id,priority\nP1,high\n", "text/csv")}, headers=H("amal.analyst"))
    assert bad.json()["status"] == "quarantined"
    assert client.post("/api/v1/datasets/core/loads", data={"entity": "payment"},
                       files={"file": ("p.csv", b"x\n1\n", "text/csv")}, headers=H("omar.overseer")).status_code == 403


def test_audit_chain_detects_tampering(client):
    assert client.get("/api/v1/audit/verify", headers=H("amal.analyst")).status_code == 403
    v = client.get("/api/v1/audit/verify", headers=H("lina.auditor")).json()
    assert v["valid"] and v["events_checked"] > 5
    with db.session_scope() as s:
        s.execute(text("UPDATE audit_event SET actor='mallory' WHERE seq=2"))  # bypasses the ORM guard
    v2 = client.get("/api/v1/audit/verify", headers=H("lina.auditor")).json()
    assert not v2["valid"] and v2["broken_at_seq"] == 2
    with db.session_scope() as s:
        orig = s.execute(text("SELECT actor FROM audit_event WHERE seq=1")).scalar()
        s.execute(text("UPDATE audit_event SET actor='system' WHERE seq=2"))
    assert orig


def test_assistant_refuses_to_approve(client):
    r = client.post("/api/v1/assistant/sessions/s1/messages", json={"text": "Please approve the outage plan"},
                    headers=H("omar.overseer")).json()
    assert r["intent"] == "refuse" and "can't approve" in r["answer"]


def test_assistant_what_if_confirm_and_cite(client):
    q = "Can the system absorb a 48-hour outage of provider X?"
    r = client.post("/api/v1/assistant/sessions/s2/messages", json={"text": q}, headers=H("omar.overseer")).json()
    assert r["intent"] == "what_if"
    act = r["actions"][0]
    assert r["scenario_draft"]["scenario"]["status"] == "draft"
    assert r["scenario_draft"]["scenario"]["shocks"][0]["duration_hours"] == 48
    r2 = client.post("/api/v1/assistant/sessions/s2/messages",
                     json={"confirm": {"scenario_ref": act["scenario_ref"], "module": act["module"]}},
                     headers=H("omar.overseer")).json()
    assert r2["citations"]["runs"], r2
    assert r2["verification"]["faithful"] and r2["verification"]["numbers_checked"] > 0
    assert f"[run:{r2['citations']['runs'][0]}]" in r2["answer"]


def test_assistant_arabic_policy_lookup(client):
    r = client.post("/api/v1/assistant/sessions/s3/messages", json={"text": "ما هي دورة التفتيش الإلزامية للبنوك؟"},
                    headers=H("amal.analyst")).json()
    assert r["language"] == "ar" and r["intent"] == "policy"
    assert r["citations"]["documents"][0]["number"] == "SC-2026/03"


def test_assistant_tool_allow_list_for_auditor(client):
    r = client.post("/api/v1/assistant/sessions/s4/messages", json={"text": "What if provider Y is down for 12 hours?"},
                    headers=H("lina.auditor"))
    assert r.status_code == 403


def test_verifier_removes_unsupported_numbers():
    out = verifier.verify("Buffer is 19.31m [run:run_abc].\nAnd failures drop by 73%.", [{"buffer": 19.3077}])
    assert "19.31" in out["answer"] and "73" not in out["answer"]
    assert not out["faithful"] and out["removed"][0]["unsupported_numbers"] == [73.0]


def test_openapi_published(client):
    spec = client.get("/api/v1/openapi.json").json()
    assert spec["openapi"].startswith("3.1") and "/api/v1/runs" in spec["paths"]


def test_snapshots_written(client):
    from qarar.core.config import get_settings
    assert any(Path(get_settings().snapshot_dir).glob("*.json"))


def test_pdf_decision_pack_with_arabic(client):
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.buffer"}, "monte_carlo_paths": 200}, headers=H("amal.analyst"))
    rid = wait_run(client, r.json()["run_id"], "amal.analyst")["run_id"]
    pdf = client.get(f"/api/v1/reports/{rid}/decision-pack.pdf", headers=H("amal.analyst"))
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-" and pdf.headers["content-type"] == "application/pdf"
    # the bundled Arabic font is embedded (no reliance on system fonts in air-gapped installs) and text is extractable
    import io

    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf.content))
    fonts = {str(f.get_object().get("/BaseFont")) for pg in reader.pages for f in (pg["/Resources"].get("/Font") or {}).values()}
    assert any("QararPlexArabic" in f for f in fonts)
    assert "حزمة القرار" in reader.pages[0].extract_text()
    html = client.post("/api/v1/reports", json={"run_id": rid, "format": "html"}, headers=H("amal.analyst")).text
    assert "حزمة القرار" in html and "Approval record" in html
