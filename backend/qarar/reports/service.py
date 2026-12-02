"""TS-14 report-svc: decision packs (DOCX / HTML-for-PDF) and XLSX/CSV exports (BR-RPT-01/03).

A decision pack holds the question, data, assumptions, results, sensitivity and approval record, in
English and Arabic. Packs are watermarked with the requesting user and time (B7 export controls).
"""

from __future__ import annotations

import csv
import html
import io
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from ..core.util import utcnow
from ..scenarios.schema import MODULES

NAVY = RGBColor(0x0B, 0x1F, 0x3A)
GOLD = RGBColor(0xC8, 0x9B, 0x3C)


def primary_table(module: str, results: dict[str, Any]) -> list[dict[str, Any]]:
    r = results.get("results", {})
    if module == "M1.outage_reroute":
        return [{k: v for k, v in p.items() if k not in ("by_payment_type", "marginal_value_of_capacity")}
                | {"marginal_value_sum": p["marginal_value_of_capacity"]["sum"]} for p in r.get("plan", [])]
    if module == "M1.schedule":
        return r.get("schedule", [])
    if module == "M1.buffer":
        return [{"percentile": k, "peak_need": v} for k, v in r.get("buffer", {}).get("peak_need_percentiles", {}).items()]
    if module == "M2.allocation":
        return [{k: v for k, v in a.items() if k != "reason_codes"} for a in r.get("allocation", [])]
    if module == "M3.triage":
        return [{k: v for k, v in a.items() if k != "reason_codes"} for a in r.get("assignments", [])]
    if module == "M4.schedule":
        return [{k: (v if not isinstance(v, dict) else f"{v.get('type')}: {', '.join(v.get('areas', []))}")
                 for k, v in c.items()} for c in r.get("calendar", [])]
    if module.startswith("STUDIO"):
        return r.get("per_bank") or r.get("affected") or r.get("trace") or []
    return []


def to_csv(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(rows: list[dict[str, Any]], kpis: list[dict[str, Any]], title: str, watermark: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Results"
    if rows:
        cols = list(rows[0].keys())
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0B1F3A")
        for r in rows:
            ws.append([r.get(c) if not isinstance(r.get(c), (list, dict)) else str(r.get(c)) for c in cols])
    k = wb.create_sheet("KPIs")
    k.append(["KPI", "المؤشر", "Value", "Unit"])
    for x in kpis:
        k.append([x["label_en"], x["label_ar"], x["value"] if not isinstance(x["value"], bool) else str(x["value"]), x["unit"]])
    meta = wb.create_sheet("About")
    meta.append(["Title", title])
    meta.append(["Exported", watermark])
    meta.append(["Classification", "Internal, confidential"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rtl(paragraph) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    bidi = pPr.makeelement(qn("w:bidi"), {})
    pPr.append(bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def decision_pack_docx(run: dict[str, Any], rec: dict[str, Any] | None, user: str) -> bytes:
    res = run.get("results") or {}
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    h = doc.add_heading("QARAR — Decision Pack", 0)
    for r in h.runs:
        r.font.color.rgb = NAVY
    p = doc.add_paragraph("حزمة القرار")
    _rtl(p)
    wm = doc.add_paragraph(f"Internal, confidential · Generated for {user} at {utcnow().isoformat(timespec='seconds')}")
    wm.runs[0].font.color.rgb = GOLD
    wm.runs[0].font.size = Pt(8)

    doc.add_heading("1. Question / السؤال", 1)
    doc.add_paragraph(f"Module: {run['module']} — {MODULES.get(run['module'], '')}")
    hl = res.get("headline") or {}
    doc.add_paragraph(hl.get("en", ""))
    _rtl(doc.add_paragraph(hl.get("ar", "")))

    doc.add_heading("2. Data and reproducibility / البيانات وإمكانية إعادة الإنتاج", 1)
    t = doc.add_table(rows=0, cols=2)
    t.style = "Light List Accent 1"
    for k, v in [("Run ID", run["run_id"]), ("Snapshot SHA-256", run.get("snapshot_hash")), ("Seed", run.get("seed")),
                 ("Monte Carlo paths", run.get("monte_carlo_paths")), ("Results SHA-256", res.get("results_sha256")),
                 ("Model versions", ", ".join(f"{a}@{b}" for a, b in (run.get("model_versions") or {}).items())),
                 ("Solver", (run.get("solver") or {}).get("solver")), ("MIP gap", (run.get("solver") or {}).get("mip_gap")),
                 ("Data quality", "passed" if not res.get("data_quality") or res["data_quality"]["passed"] else "FAILED")]:
        row = t.add_row().cells
        row[0].text, row[1].text = str(k), str(v)

    doc.add_heading("3. Assumptions / الافتراضات", 1)
    for k, v in (res.get("parameters") or {}).items():
        if not isinstance(v, (dict, list)):
            doc.add_paragraph(f"{k}: {v}", style="List Bullet")
    scn = res.get("scenario") or {}
    if scn.get("ref"):
        doc.add_paragraph(f"Scenario {scn['ref']}: " + "; ".join(s["type"] for s in scn.get("shocks", [])))

    doc.add_heading("4. Results / النتائج", 1)
    kt = doc.add_table(rows=1, cols=3)
    kt.style = "Light Grid Accent 1"
    kt.rows[0].cells[0].text, kt.rows[0].cells[1].text, kt.rows[0].cells[2].text = "KPI", "المؤشر", "Value"
    for k in res.get("kpis", []):
        c = kt.add_row().cells
        c[0].text, c[1].text, c[2].text = k["label_en"], k["label_ar"], f"{k['value']} {k['unit']}".strip()

    doc.add_heading("5. Explanation and sensitivity / التفسير والحساسية", 1)
    for b in (res.get("binding_constraints") or [])[:12]:
        doc.add_paragraph(", ".join(f"{a}={v}" for a, v in b.items() if a != "label_ar"), style="List Bullet")
    for sns in (res.get("results") or {}).get("sensitivity", []):
        doc.add_paragraph(f"Relaxing {sns['label_en']} by {sns['relaxed_by_pct']:.0f}% improves the objective by {sns['objective_gain']}",
                          style="List Bullet")
    inv = res.get("invariants") or {}
    doc.add_paragraph(f"Invariant checks: {'passed' if inv.get('passed', True) else 'FAILED: ' + '; '.join(inv.get('errors', []))}")

    doc.add_heading("6. Approval record / سجل الموافقة", 1)
    if rec:
        doc.add_paragraph(f"Recommendation {rec['id']} · status {rec['status']} · maker {rec['maker']} · "
                          f"levels {rec['levels_done']}/{rec['levels_required']}")
        for a in rec["approvals"]:
            doc.add_paragraph(f"Level {a['level']}: {a['decision']} by {a['approver']} at {a['decided_at']} — {a['comment']}",
                              style="List Bullet")
    else:
        doc.add_paragraph("Not yet submitted for approval.")
    doc.add_paragraph("QARAR recommends; people and existing systems act. / قرار يوصي؛ والقرار للإنسان.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def decision_pack_html(run: dict[str, Any], rec: dict[str, Any] | None, user: str) -> str:
    """Print-ready HTML (render to PDF with WeasyPrint in deployment, or the browser's print dialog)."""
    res = run.get("results") or {}
    e = html.escape
    kpis = "".join(f"<tr><td>{e(k['label_en'])}</td><td dir='rtl'>{e(k['label_ar'])}</td><td>{e(str(k['value']))} {e(k['unit'])}</td></tr>"
                   for k in res.get("kpis", []))
    appr = "".join(f"<li>Level {a['level']}: <b>{e(a['decision'])}</b> by {e(a['approver'])} — {e(a['comment'])}</li>"
                   for a in (rec or {}).get("approvals", []))
    hl = res.get("headline") or {}
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>QARAR decision pack {e(run['run_id'])}</title>
<style>body{{font-family:Inter,'Noto Naskh Arabic',sans-serif;color:#0b1f3a;margin:32px}}h1{{color:#0b1f3a}}
.wm{{color:#c89b3c;font-size:11px}}table{{border-collapse:collapse;width:100%}}td{{border-bottom:1px solid #dde3ea;padding:6px}}
.ar{{direction:rtl;text-align:right}}</style></head><body>
<h1>QARAR — Decision Pack <span class="ar">حزمة القرار</span></h1>
<div class="wm">Internal, confidential · {e(user)} · {utcnow().isoformat(timespec='seconds')}</div>
<h2>Question</h2><p>{e(run['module'])} — {e(MODULES.get(run['module'], ''))}</p><p>{e(hl.get('en', ''))}</p><p class="ar">{e(hl.get('ar', ''))}</p>
<h2>Data</h2><p>Run {e(run['run_id'])} · snapshot {e(str(run.get('snapshot_hash')))} · seed {run.get('seed')}</p>
<h2>Results</h2><table>{kpis}</table>
<h2>Approval record</h2><ul>{appr or '<li>Not yet submitted</li>'}</ul></body></html>"""
