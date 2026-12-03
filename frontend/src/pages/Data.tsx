import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, currentUser } from "../api";
import { bearer } from "../auth";
import { DataTable, ErrorNote, Loading, Tag, useLang } from "../components/common";
import { date } from "../format";

const ENTITIES = ["payment", "loan_application", "aml_alert", "prudential_indicator"];

export default function Data() {
  const { t } = useTranslation();
  const lang = useLang();
  const [loads, setLoads] = useState<any[] | null>(null);
  const [sources, setSources] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [err, setErr] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [up, setUp] = useState<{ source: string; entity: string; file: File | null; total: string; column: string }>(
    { source: "core_banking", entity: "payment", file: null, total: "", column: "amount" });
  const [src, setSrc] = useState({ name: "", kind: "sql", entity: "payment", query: "select * from payments", url: "", records_path: "" });

  const load = () => {
    api("/datasets/loads").then(setLoads).catch(setErr);
    api("/datasets/sources").then(setSources).catch(() => {});
  };
  useEffect(load, []);
  const open = (id: string) => api(`/datasets/loads/${id}`).then(setSel).catch(setErr);

  const upload = async () => {
    if (!up.file) return;
    setErr(null); setBusy(true);
    try {
      const fd = new FormData();
      fd.append("entity", up.entity); fd.append("file", up.file);
      if (up.total) { fd.append("control_total", up.total); fd.append("control_column", up.column); }
      const r = await fetch(`/api/v1/datasets/${encodeURIComponent(up.source)}/loads`, {
        method: "POST", body: fd, headers: { Authorization: `Bearer ${await bearer(currentUser())}` } });
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || body.title);
      load(); open(body.load_id);
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const addSource = async () => {
    setErr(null);
    const config = src.kind === "sql" ? { query: src.query } : { url: src.url, ...(src.records_path ? { records_path: src.records_path } : {}) };
    try { await api("/datasets/sources", { method: "POST", json: { name: src.name, kind: src.kind, entity: src.entity, config } }); load(); }
    catch (e) { setErr(e); }
  };
  const pull = async (id: string) => {
    setErr(null); setBusy(true);
    try { const r = await api(`/datasets/sources/${id}/pull`, { method: "POST", json: {} }); load(); setSel(r); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };

  return (
    <>
      <header className="page-head">
        <h1>{t("data.title")}</h1>
        <p className="lead">{t("data.lead")}</p>
      </header>
      <ErrorNote error={err} />
      <div className="grid-2">
        <div className="stack">
          <div className="sheet">
            <h2>{t("data.loads")}</h2>
            {!loads ? <Loading /> : loads.length === 0 ? <p className="muted">{t("data.empty")}</p> : (
              <DataTable rows={loads} onRow={(r) => open(r.load_id)} cols={[
                { key: "created_at", label: t("data.when"), render: (r) => date(r.created_at, lang) },
                { key: "source", label: t("data.source"), render: (r) => <>{r.source}<div className="muted small">{r.connector} · {r.filename}</div></> },
                { key: "entity", label: t("data.entity") },
                { key: "rows", label: t("data.rows"), num: true },
                { key: "status", label: t("run.status"), render: (r) => <Tag status={r.status === "accepted" ? "approved" : "rejected"} /> },
                { key: "critical_failures", label: t("data.failures"), render: (r) => r.critical_failures.join(", ") || "—" },
              ]} />
            )}
          </div>
          {sel && (
            <div className="sheet">
              <h2>{t("data.detail")}: <span className="mono">{sel.load_id}</span></h2>
              <div className={`notice ${sel.status === "accepted" ? "ok" : "bad"}`} style={{ marginBottom: 12 }}>
                {sel.status === "accepted" ? t("data.accepted") : t("data.quarantined")}
              </div>
              <DataTable rows={sel.quality.results} cols={[
                { key: "rule", label: t("data.rule") }, { key: "kind", label: t("data.kind") }, { key: "column", label: t("data.column") },
                { key: "critical", label: t("data.critical") },
                { key: "passed", label: t("data.result"), render: (r) => <Tag status={r.passed ? "approved" : r.critical ? "rejected" : "pending"} /> },
                { key: "detail", label: t("data.detail_col") },
              ]} />
              <h3 style={{ margin: "14px 0 6px" }}>{t("data.lineage")}</h3>
              <dl className="kv">
                <dt>{t("data.source")}</dt><dd>{sel.lineage.source_system}</dd>
                <dt>{t("data.file")}</dt><dd className="mono">{sel.lineage.file}</dd>
                <dt>{t("data.batch")}</dt><dd className="mono">{sel.lineage.load_batch}</dd>
                <dt>{t("data.transform")}</dt><dd className="mono">{sel.lineage.transformation}</dd>
                <dt>SHA-256</dt><dd className="mono">{sel.lineage.content_sha256}</dd>
                <dt>{t("data.pseudonymised")}</dt>
                <dd>{Object.entries(sel.lineage.fields).filter(([, f]: any) => f.pseudonymised).map(([k]) => k).join(", ") || "—"}</dd>
              </dl>
            </div>
          )}
        </div>
        <div className="stack">
          <div className="sheet">
            <h2>{t("data.upload")}</h2>
            <div className="stack" style={{ gap: 10 }}>
              <label className="field">{t("data.source")}<input value={up.source} onChange={(e) => setUp({ ...up, source: e.target.value })} /></label>
              <label className="field">{t("data.entity")}
                <select value={up.entity} onChange={(e) => setUp({ ...up, entity: e.target.value })}>{ENTITIES.map((x) => <option key={x}>{x}</option>)}</select></label>
              <label className="field">{t("data.file")}
                <input type="file" accept=".csv,.xlsx,.json,.xml" onChange={(e) => setUp({ ...up, file: e.target.files?.[0] ?? null })} />
                <span className="muted small">{t("data.formats")}</span></label>
              <div className="fields">
                <label className="field">{t("data.control_total")}<input value={up.total} onChange={(e) => setUp({ ...up, total: e.target.value })} inputMode="decimal" /></label>
                <label className="field">{t("data.control_column")}<input value={up.column} onChange={(e) => setUp({ ...up, column: e.target.value })} /></label>
              </div>
              <div className="row"><span className="spacer" /><button className="btn" disabled={!up.file || busy} onClick={upload}>{t("data.upload_btn")}</button></div>
            </div>
          </div>
          <div className="sheet">
            <h2>{t("data.sources")}</h2>
            {sources.length > 0 && (
              <DataTable rows={sources} cols={[
                { key: "name", label: t("studio.name"), render: (r) => <>{r.name}<div className="muted small">{r.kind} → {r.entity}</div></> },
                { key: "act", label: "", render: (r) => <button className="btn quiet small" disabled={busy} onClick={() => pull(r.id)}>{t("data.pull")}</button> },
              ]} />
            )}
            <div className="stack" style={{ gap: 10, marginTop: 12 }}>
              <div className="fields">
                <label className="field">{t("studio.name")}<input value={src.name} onChange={(e) => setSrc({ ...src, name: e.target.value })} placeholder="core_banking" /></label>
                <label className="field">{t("data.kind")}
                  <select value={src.kind} onChange={(e) => setSrc({ ...src, kind: e.target.value })}><option value="sql">SQL</option><option value="rest">REST</option></select></label>
                <label className="field">{t("data.entity")}
                  <select value={src.entity} onChange={(e) => setSrc({ ...src, entity: e.target.value })}>{ENTITIES.map((x) => <option key={x}>{x}</option>)}</select></label>
              </div>
              {src.kind === "sql" ? (
                <label className="field">{t("data.query")}<textarea className="mono" rows={3} value={src.query} onChange={(e) => setSrc({ ...src, query: e.target.value })} />
                  <span className="muted small">{t("data.sql_hint", { name: (src.name || "name").toUpperCase() })}</span></label>
              ) : (<>
                <label className="field">URL<input value={src.url} onChange={(e) => setSrc({ ...src, url: e.target.value })} placeholder="https://ips.internal/api/payments" /></label>
                <label className="field">{t("data.records_path")}<input value={src.records_path} onChange={(e) => setSrc({ ...src, records_path: e.target.value })} placeholder="data.items" />
                  <span className="muted small">{t("data.rest_hint")}</span></label>
              </>)}
              <div className="row"><span className="spacer" /><button className="btn quiet" disabled={src.name.length < 3} onClick={addSource}>{t("data.add_source")}</button></div>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
