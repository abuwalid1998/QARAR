import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, currentUser, type Meta, type RunSummary, type Scenario } from "../api";
import { DataTable, ErrorNote, Tag, useLang } from "../components/common";
import { ModuleRunner } from "../components/ModuleRunner";
import { MODULE_LABEL, num, SHOCK_LABEL, tr } from "../format";

const ENGINES = ["STUDIO.credit_stress", "STUDIO.deposit_run", "STUDIO.contagion", "STUDIO.reverse_stress"];
const TEMPLATES: Record<string, any> = {
  provider_outage: { type: "provider_outage", channel_ids: ["IPS-X"], start_hour: 0, duration_hours: 48, surviving_capacity_haircut: 1 },
  payment_spike: { type: "payment_spike", volume_multiplier: 1.3, payment_types: [] },
  deposit_run: { type: "deposit_run", run_pct_by_segment: { retail_less_stable: 15, corporate: 20 }, horizon_days: 5 },
  pd_lgd_shift: { type: "pd_lgd_shift", pd_multiplier: 1.5, lgd_add: 0.05 },
  macro_shock: { type: "macro_shock", gdp_pct: -4, unemployment_pp: 3, fiscal_arrears_pct: 30 },
  institution_failure: { type: "institution_failure", institution_ids: ["BANK01"] },
};

export default function Studio({ meta }: { meta: Meta }) {
  const { t } = useTranslation();
  const lang = useLang();
  const nav = useNavigate();
  const [search] = useSearchParams();
  const [tab, setTab] = useState(search.get("run") ? "engines" : "library");
  const engine = search.get("m") && ENGINES.includes(search.get("m")!) ? search.get("m")! : ENGINES[0];
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [name, setName] = useState("");
  const [shocks, setShocks] = useState<any[]>([]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [cmp, setCmp] = useState<any>(null);
  const [err, setErr] = useState<any>(null);
  const load = () => {
    api<Scenario[]>("/scenarios").then(setScenarios).catch(setErr);
    api<RunSummary[]>("/runs?limit=40").then((r) => setRuns(r.filter((x) => x.status === "succeeded"))).catch(setErr);
  };
  useEffect(load, []);

  const save = async () => {
    setErr(null);
    try { await api("/scenarios", { method: "POST", json: { name, shocks } }); setName(""); setShocks([]); load(); } catch (e) { setErr(e); }
  };
  const setStatus = async (s: Scenario, status: string) => {
    try { await api(`/scenarios/${s.id}/versions/${s.version}/status`, { method: "POST", json: { status } }); load(); } catch (e) { setErr(e); }
  };
  const compare = async () => {
    try { setCmp(await api("/runs/compare", { method: "POST", json: { run_ids: picked } })); } catch (e) { setErr(e); }
  };

  return (
    <>
      <header className="page-head">
        <h1>{t("studio.title")}</h1>
        <p className="lead">{t("studio.lead")}</p>
      </header>
      <div className="tabs" role="tablist">
        {[["library", t("studio.library")], ["engines", t("studio.stress")], ["compare", t("studio.compare")]].map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      <ErrorNote error={err} />
      {tab === "library" && (
        <div className="grid-2">
          <div className="sheet">
            <DataTable rows={scenarios} cols={[
              { key: "name", label: t("studio.name") },
              { key: "shocks", label: lang === "ar" ? "الصدمات" : "Shocks", render: (s) => s.shocks.map((x: any) => tr(SHOCK_LABEL, x.type, lang)).join(lang === "ar" ? "، " : ", ") },
              { key: "version", label: "v", num: true },
              { key: "status", label: t("run.status"), render: (s) => <Tag status={s.status} /> },
              { key: "act", label: "", render: (s) => s.status === "draft" && s.owner === currentUser()
                ? <button className="btn quiet small" onClick={() => setStatus(s, "confirmed")}>{t("studio.confirm")}</button>
                : s.status === "confirmed" && s.owner !== currentUser()
                  ? <button className="btn quiet small" onClick={() => setStatus(s, "approved")}>{t("studio.approve")}</button> : null },
            ]} />
          </div>
          <div className="sheet">
            <h2>{t("studio.new")}</h2>
            <div className="stack" style={{ gap: 10 }}>
              <label className="field">{t("studio.name")}<input value={name} onChange={(e) => setName(e.target.value)} /></label>
              {shocks.map((s, i) => (
                <label className="field" key={i}>{tr(SHOCK_LABEL, s.type, lang)}
                  <textarea className="mono" rows={3} defaultValue={JSON.stringify(s, null, 1)}
                    onBlur={(e) => { try { const v = JSON.parse(e.target.value); setShocks(shocks.map((x, j) => (j === i ? v : x))); } catch { setErr(new Error("Invalid JSON")); } }} />
                </label>
              ))}
              <div className="row">
                <select aria-label={t("studio.add_shock")} onChange={(e) => { if (e.target.value) setShocks([...shocks, TEMPLATES[e.target.value]]); e.target.value = ""; }} defaultValue="">
                  <option value="">{t("studio.add_shock")}…</option>
                  {Object.keys(TEMPLATES).map((k) => <option key={k} value={k}>{tr(SHOCK_LABEL, k, lang)}</option>)}
                </select>
                <span className="spacer" />
                <button className="btn" disabled={name.length < 3 || !shocks.length} onClick={save}>{t("studio.save")}</button>
              </div>
            </div>
          </div>
        </div>
      )}
      {tab === "engines" && (
        <>
          <div className="tabs" role="tablist">
            {ENGINES.map((m) => (
              <button key={m} role="tab" aria-selected={m === engine} className={m === engine ? "on" : ""} onClick={() => nav(`?m=${m}`)}>{tr(MODULE_LABEL, m, lang)}</button>
            ))}
          </div>
          <ModuleRunner key={engine} module={engine} fields={meta.forms[engine] || []} />
        </>
      )}
      {tab === "compare" && (
        <div className="stack">
          <div className="sheet">
            <p className="muted" style={{ marginBottom: 10 }}>{t("studio.compare_hint")}</p>
            <DataTable rows={runs} cols={[
              { key: "pick", label: "", render: (r) => <input type="checkbox" aria-label={r.run_id} checked={picked.includes(r.run_id)}
                onChange={(e) => setPicked(e.target.checked ? [...picked, r.run_id].slice(-4) : picked.filter((x) => x !== r.run_id))} /> },
              { key: "module", label: t("run.choose_module"), render: (r) => tr(MODULE_LABEL, r.module, lang) },
              { key: "headline", label: "", render: (r) => r.headline?.[lang] },
              { key: "run_id", label: "ID", render: (r) => <span className="mono">{r.run_id}</span> },
            ]} />
            <div className="row" style={{ marginTop: 12 }}>
              <button className="btn" disabled={picked.length < 2} onClick={compare}>{t("studio.compare_btn")}</button>
            </div>
          </div>
          {cmp && (
            <div className="sheet">
              <DataTable rows={cmp.kpis} cols={[
                { key: "label", label: "KPI", render: (k: any) => (lang === "ar" ? k.label_ar : k.label_en) },
                ...cmp.runs.map((r: any, i: number) => ({
                  key: `r${i}`, num: true, label: r.scenario?.ref || r.run_id,
                  render: (k: any) => {
                    const v = k.values[i]; const d = k.delta_vs_first[i];
                    return <>{typeof v === "number" ? num(v, lang) : String(v ?? "—")}{i > 0 && d != null && <div className="muted small">{d >= 0 ? "+" : ""}{num(d, lang)}</div>}</>;
                  },
                })),
              ]} />
            </div>
          )}
        </div>
      )}
    </>
  );
}
