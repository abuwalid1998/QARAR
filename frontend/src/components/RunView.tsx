import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, download, type RunResults } from "../api";
import { date, num } from "../format";
import { Decision, ErrorNote, Ledger, Tag, useLang } from "./common";
import { ModuleCharts } from "./ModuleCharts";

export function RunView({ run, onChange }: { run: RunResults; onChange?: () => void }) {
  const { t } = useTranslation();
  const lang = useLang();
  const [err, setErr] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const r = run.results || {};
  const sens: any[] = r.sensitivity || [];
  const binding = run.binding_constraints || [];
  const families = Object.entries(
    binding.reduce((acc: Record<string, number>, b: any) => {
      const label = (lang === "ar" ? b.label_ar : b.label_en) || b.family;
      acc[label] = (acc[label] || 0) + 1;
      return acc;
    }, {}),
  );

  const submit = async () => {
    setBusy(true);
    try {
      await api(`/recommendations/${run.recommendation_id}/submit`, { method: "POST", json: {} });
      onChange?.();
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  return (
    <div>
      <Decision headline={run.headline || ""} failed={!run.invariants?.passed}
        cite={<>
          <span className="mono">[run:{run.run_id}]</span>
          <span>{date(run.finished_at, lang)}</span>
          <span>{run.created_by}</span>
          {run.scenario?.ref && <span>{t("run.scenario")}: <span className="mono">{run.scenario.ref}</span></span>}
        </>} />
      <Ledger kpis={run.kpis} />
      <ModuleCharts run={run} />

      <div className="grid-2" style={{ marginTop: 18 }}>
        <div className="sheet">
          <h2>{t("run.why")}</h2>
          <div className={`notice ${run.invariants?.passed ? "ok" : "bad"}`} style={{ marginBottom: 12 }}>
            {run.invariants?.passed ? t("run.invariants_ok") : `${t("run.invariants_fail")}: ${run.invariants.errors.join("; ")}`}
          </div>
          {families.length > 0 && (<>
            <h3 style={{ marginBottom: 6 }}>{t("run.binding")}</h3>
            <ul style={{ marginTop: 0 }}>
              {families.map(([label, n]) => <li key={label}>{label}{n > 1 ? ` (${num(n, lang)})` : ""}</li>)}
            </ul>
          </>)}
          {binding.some((b: any) => b.dual !== undefined && b.dual !== null) && (
            <p className="muted small">{lang === "ar"
              ? "الأسعار الظلية (المتغيرات الثنائية) تبيّن قيمة وحدة إضافية من كل قيد."
              : "Shadow prices (duals) show what one more unit of each constrained resource is worth."}</p>
          )}
          {sens.length > 0 && (<>
            <h3 style={{ margin: "12px 0 6px" }}>{t("run.sensitivity")}</h3>
            <ul style={{ marginTop: 0 }}>
              {sens.map((s) => <li key={s.family}>{lang === "ar" ? s.label_ar : s.label_en}: +{num(s.objective_gain, lang, 4)} {t("run.gain")}</li>)}
            </ul>
          </>)}
        </div>
        <div className="sheet">
          <h2>{t("run.reproducibility")}</h2>
          <dl className="kv">
            <dt>{t("run.snapshot")}</dt><dd className="mono">{run.snapshot_hash?.slice(0, 20)}…</dd>
            <dt>{t("run.seed")}</dt><dd>{run.seed}</dd>
            <dt>{t("run.solver")}</dt><dd>{run.solver?.solver || "—"}</dd>
            <dt>{t("run.gap")}</dt><dd>{run.solver?.mip_gap != null ? `${num(100 * run.solver.mip_gap, lang, 3)}%` : "—"}</dd>
            <dt>{t("run.models")}</dt><dd>{Object.entries(run.model_versions || {}).map(([m, v]) => `${m}@${v}`).join(", ")}</dd>
            <dt>SHA-256</dt><dd className="mono">{run.results_sha256?.slice(0, 20)}…</dd>
          </dl>
          <div className="row" style={{ marginTop: 16 }}>
            {run.recommendation_id && run.recommendation_status === "draft" && (
              <button className="btn seal" onClick={submit} disabled={busy}>{t("run.submit")}</button>
            )}
            {run.recommendation_status && run.recommendation_status !== "draft" && <Tag status={run.recommendation_status} />}
            <button className="btn quiet small" onClick={() => download(`/reports/${run.run_id}/decision-pack.pdf`, `QARAR-${run.run_id}.pdf`).catch(setErr)}>{t("run.pack_pdf")}</button>
            <button className="btn quiet small" onClick={() => download(`/reports/${run.run_id}/decision-pack.docx`, `QARAR-${run.run_id}.docx`).catch(setErr)}>{t("run.pack")}</button>
            <button className="btn quiet small" onClick={() => download(`/runs/${run.run_id}/export.xlsx`, `${run.run_id}.xlsx`).catch(setErr)}>{t("run.export_xlsx")}</button>
            <button className="btn quiet small" onClick={() => download(`/runs/${run.run_id}/export.csv`, `${run.run_id}.csv`).catch(setErr)}>{t("run.export_csv")}</button>
            <Link className="btn quiet small" to={`/assistant?run=${run.run_id}`} style={{ textDecoration: "none" }}>{t("run.ask")}</Link>
          </div>
          <ErrorNote error={err} />
        </div>
      </div>
    </div>
  );
}
