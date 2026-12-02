"""TS-14 report-svc: decision packs (DOCX / HTML-for-PDF) and XLSX/CSV exports (BR-RPT-01/03).

A decision pack holds the question, data, assumptions, results, sensitivity and approval record, in
English and Arabic. Packs are watermarked with the requesting user and time (B7 export controls).
"""

from __future__ import annotations

import csv
import html
import io
from pathlib import Path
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


FONT_DIR = Path(__file__).parent / "fonts"


def _font_faces() -> str:
    """One family per subset; the font-family fallback chain picks per character, which keeps Arabic shaping intact
    (a single family split by unicode-range mis-shapes Arabic in WeasyPrint)."""
    faces = []
    for w in (400, 600):
        for subset, fam in (("latin", "QararPlexLatin"), ("arabic", "QararPlexArabic")):
            f = FONT_DIR / f"ibm-plex-sans-arabic-{subset}-{w}-normal.woff"
            faces.append(f"@font-face{{font-family:'{fam}';font-weight:{w};src:url('{f.as_uri()}') format('woff');}}")
    return "".join(faces)


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "yes / نعم" if v else "no / لا"
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e12:
            return f"{int(v):,}"
        a = abs(v)
        return f"{v:,.0f}" if a >= 1000 else f"{v:,.2f}" if a >= 1 else f"{v:.4g}"
    return str(v)


def decision_pack_html(run: dict[str, Any], rec: dict[str, Any] | None, user: str, *, for_pdf: bool = False) -> str:
    """Bilingual decision pack (BR-RPT-01): question, data, assumptions, results, sensitivity, approval record.

    The same document is served as HTML and rendered to PDF with WeasyPrint, using the bundled IBM Plex Sans
    Arabic font so Arabic shapes correctly on air-gapped servers. Every page carries the export watermark.
    """
    res = run.get("results") or {}
    e = html.escape
    hl = res.get("headline") or {}
    stamp = f"Internal, confidential · {user} · {utcnow().isoformat(timespec='seconds')}"
    kpis = "".join(f"<tr><td>{e(k['label_en'])}</td><td class='ar'>{e(k['label_ar'])}</td>"
                   f"<td class='num'>{e(_fmt(k['value']))} {e(k['unit'])}</td></tr>" for k in res.get("kpis", []))
    params = "".join(f"<tr><td>{e(str(k))}</td><td>{e(_fmt(v))}</td></tr>" for k, v in (res.get("parameters") or {}).items()
                     if not isinstance(v, (dict, list)))
    scn = res.get("scenario") or {}
    shocks = "".join(f"<li>{e(s_['type'])}: {e(', '.join(f'{a}={b}' for a, b in s_.items() if a != 'type'))}</li>"
                     for s_ in scn.get("shocks", []))
    binding = "".join(f"<li>{e(b.get('label_en') or b.get('family', ''))}"
                      f"{(' / <span class=ar>' + e(b['label_ar']) + '</span>') if b.get('label_ar') else ''}"
                      f"{(' — dual ' + e(_fmt(b['dual']))) if b.get('dual') not in (None, 0) else ''}</li>"
                      for b in (res.get("binding_constraints") or [])[:15])
    sens = "".join(f"<li>{e(x['label_en'])} / <span class=ar>{e(x['label_ar'])}</span>: +{e(_fmt(x['objective_gain']))} "
                   f"if relaxed {x['relaxed_by_pct']:.0f}%</li>" for x in (res.get("results") or {}).get("sensitivity", []))
    inv = res.get("invariants") or {}
    appr = "".join(f"<tr><td>{a['level']}</td><td>{e(a['decision'])}</td><td>{e(a['approver'])}</td><td>{e(a['decided_at'][:16])}</td>"
                   f"<td>{e(a['comment'])}{(' <code>' + e(str(a['override'])) + '</code>') if a.get('override') else ''}</td></tr>"
                   for a in (rec or {}).get("approvals", []))
    rec_line = (f"Recommendation {e(rec['id'])}: <b>{e(rec['status'])}</b>, prepared by {e(rec['maker'])}, "
                f"{rec['levels_done']}/{rec['levels_required']} sign-off levels") if rec else "Not yet submitted for approval."
    mv = ", ".join(f"{a}@{b}" for a, b in (run.get("model_versions") or {}).items())
    sv = run.get("solver") or {}
    css = f"""{_font_faces() if for_pdf else ''}
@page {{ size: A4; margin: 22mm 18mm 20mm;
  @top-left {{ content: "QARAR · قرار"; font: 600 9pt QararPlexLatin, QararPlexArabic, sans-serif; color: #0F5257; }}
  @top-right {{ content: "{e(stamp)}"; font: 7.5pt QararPlexLatin, sans-serif; color: #A57A10; }}
  @bottom-right {{ content: "Page " counter(page) " / " counter(pages); font: 8pt QararPlexLatin, sans-serif; color: #7b8a90; }} }}
body {{ font-family: {"QararPlexLatin, QararPlexArabic" if for_pdf else "'IBM Plex Sans Arabic'"}, 'Noto Naskh Arabic', sans-serif; color: #15232d;
  font-size: 10pt; line-height: 1.5; margin: {"0" if for_pdf else "32px auto; max-width: 860px"}; }}
h1 {{ font-size: 20pt; margin: 0 0 4pt; color: #0F5257; }}
h2 {{ font-size: 12pt; margin: 18pt 0 6pt; padding-bottom: 3pt; border-bottom: 1px solid #d3dcd9; }}
.decision {{ border-left: 5px solid #D9A21B; padding: 4pt 0 4pt 12pt; margin: 12pt 0; }}
.decision p {{ margin: 0 0 4pt; font-size: 13pt; font-weight: 600; }}
.ar {{ direction: rtl; unicode-bidi: embed; text-align: right; }}
p.ar, div.ar {{ display: block; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border-bottom: 1px solid #e6ecea; padding: 4pt 6pt; vertical-align: top; text-align: left; }}
th {{ color: #4a5a63; font-weight: 600; }}
td.num {{ text-align: right; white-space: nowrap; }}
code, .mono {{ font-family: monospace; font-size: 8.5pt; }}
.ok {{ color: #2E7A4E; }} .bad {{ color: #B0392C; }}
.foot {{ margin-top: 22pt; font-size: 8.5pt; color: #7b8a90; }}"""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>QARAR decision pack {e(run['run_id'])}</title>
<style>{css}</style></head><body>
<h1>Decision pack · <span class="ar">حزمة القرار</span></h1>
<div class="mono">{e(stamp)}</div>
<h2>1. Question / <span class="ar">السؤال</span></h2>
<p>{e(run['module'])}: {e(MODULES.get(run['module'], ''))}</p>
<div class="decision"><p>{e(hl.get('en', ''))}</p><p class="ar">{e(hl.get('ar', ''))}</p></div>
<h2>2. Data and reproducibility / <span class="ar">البيانات وإمكانية إعادة الإنتاج</span></h2>
<table>
<tr><th>Run</th><td class="mono">{e(run['run_id'])}</td></tr>
<tr><th>Input snapshot (SHA-256)</th><td class="mono">{e(str(run.get('snapshot_hash')))}</td></tr>
<tr><th>Results digest (SHA-256)</th><td class="mono">{e(str(res.get('results_sha256')))}</td></tr>
<tr><th>Seed / Monte Carlo paths</th><td>{run.get('seed')} / {run.get('monte_carlo_paths')}</td></tr>
<tr><th>Model versions</th><td class="mono">{e(mv)}</td></tr>
<tr><th>Solver / MIP gap</th><td>{e(str(sv.get('solver')))} / {e(_fmt(sv.get('mip_gap')) if sv.get('mip_gap') is not None else '—')}</td></tr>
<tr><th>Data quality</th><td>{'passed' if not res.get('data_quality') or res['data_quality'].get('passed') else 'FAILED'}</td></tr>
</table>
<h2>3. Assumptions / <span class="ar">الافتراضات</span></h2>
<table>{params}</table>
{f"<p>Scenario <span class='mono'>{e(scn['ref'])}</span></p><ul>{shocks}</ul>" if scn.get('ref') else "<p>Baseline: no scenario shocks.</p>"}
<h2>4. Results / <span class="ar">النتائج</span></h2>
<table><tr><th>KPI</th><th class="ar">المؤشر</th><th class="num">Value</th></tr>{kpis}</table>
<h2>5. Explanation and sensitivity / <span class="ar">التفسير والحساسية</span></h2>
<p class="{'ok' if inv.get('passed', True) else 'bad'}">Invariant checks: {'all passed' if inv.get('passed', True) else 'FAILED: ' + e('; '.join(inv.get('errors', [])))}</p>
{f"<p>Binding constraints:</p><ul>{binding}</ul>" if binding else ""}
{f"<p>If a limit moved:</p><ul>{sens}</ul>" if sens else ""}
<h2>6. Approval record / <span class="ar">سجل الموافقة</span></h2>
<p>{rec_line}</p>
{f"<table><tr><th>Level</th><th>Decision</th><th>Approver</th><th>Time (UTC)</th><th>Comment</th></tr>{appr}</table>" if appr else ""}
<p class="foot">QARAR recommends; people and existing systems act. <span class="ar">قرار يوصي؛ والقرار للإنسان.</span></p>
</body></html>"""


def decision_pack_pdf(run: dict[str, Any], rec: dict[str, Any] | None, user: str) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as e:  # library or its Pango system dependency missing
        raise RuntimeError(f"PDF rendering is unavailable on this server: {e}") from e
    return HTML(string=decision_pack_html(run, rec, user, for_pdf=True), base_url=str(FONT_DIR)).write_pdf()
