import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, type Recommendation } from "../api";
import { ErrorNote, Loading, Tag, useLang } from "../components/common";
import { date, hijri, kpiValue, MODULE_LABEL, num, tr, unit } from "../format";

const ROUTE: Record<string, string> = {
  "M1.outage_reroute": "/liquidity?m=M1.outage_reroute", "M1.buffer": "/liquidity?m=M1.buffer", "M1.schedule": "/liquidity?m=M1.schedule",
  "M2.allocation": "/credit", "M3.triage": "/aml", "M4.schedule": "/supervision",
};

export default function Overview() {
  const { t } = useTranslation();
  const lang = useLang();
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState<any>(null);
  useEffect(() => { api("/dashboard").then(setD).catch(setErr); }, []);
  if (err) return <ErrorNote error={err} />;
  if (!d) return <Loading />;
  const latest = Object.entries(d.latest_by_module) as [string, any][];
  const today = new Date().toISOString();
  return (
    <>
      <header className="page-head">
        <h1>{t("overview.title")}</h1>
        <p className="lead">{t("overview.lead")}</p>
        <p className="muted small" style={{ marginTop: 6 }}>{date(today, lang)} — {hijri(today, lang)}</p>
      </header>
      <div className="grid-2">
        <section className="sheet" aria-labelledby="ledger-h">
          <h2 id="ledger-h" className="sr-only" hidden>{t("overview.title")}</h2>
          {latest.length === 0 ? (
            <p>{t("overview.empty")} <Link to="/liquidity">{t("nav.liquidity")}</Link></p>
          ) : (
            <div className="overview-list">
              {latest.map(([module, x]) => (
                <div className="overview-item" key={module}>
                  <div className="what">{tr(MODULE_LABEL, module, lang)}<div className="muted small">{date(x.finished_at, lang)}</div></div>
                  <div>
                    <p className="said">{x.headline?.[lang]}</p>
                    <p className="muted small" style={{ marginTop: 4 }}>
                      {x.kpis.slice(0, 3).map((k: any) => `${lang === "ar" ? k.label_ar : k.label_en}: ${kpiValue(k, lang)} ${unit(k.unit, lang)}`).join(lang === "ar" ? "؛ " : "; ")}
                    </p>
                  </div>
                  <Link to={`${ROUTE[module] ?? "/studio"}${(ROUTE[module] ?? "/studio").includes("?") ? "&" : "?"}run=${x.run_id}`}>{t("run.details")}</Link>
                </div>
              ))}
            </div>
          )}
        </section>
        <div className="stack">
          <section className="sheet">
            <h2>{t("overview.open_approvals")}</h2>
            {d.open_approvals.length === 0 ? <p className="muted">{t("overview.none_pending")}</p> : (
              <ul style={{ paddingInlineStart: 18, margin: 0 }}>
                {d.open_approvals.map((r: Recommendation) => (
                  <li key={r.id} style={{ marginBottom: 6 }}><Link to={`/approvals?rec=${r.id}`}>{r.title}</Link>{" "}
                    <span className="muted small">{r.levels_done}/{r.levels_required}</span></li>
                ))}
              </ul>
            )}
          </section>
          <section className="sheet">
            <h2>{t("nav.audit")}</h2>
            <div className={`notice ${d.audit_chain.valid ? "ok" : "bad"}`}>
              {d.audit_chain.valid ? `${t("overview.chain_ok")}: ${num(d.audit_chain.events_checked, lang)} ${t("overview.events")}`
                : `${t("overview.chain_broken")} ${d.audit_chain.broken_at_seq}`}
            </div>
            <dl className="kv" style={{ marginTop: 12 }}>
              <dt>{t("overview.runs")}</dt>
              <dd>{Object.entries(d.runs_by_status).map(([s, n]: any) => <span key={s} style={{ marginInlineEnd: 8 }}><Tag status={s} /> {num(n, lang)}</span>)}</dd>
              <dt>{t("overview.recommendations")}</dt>
              <dd>{Object.entries(d.recommendations_by_status).map(([s, n]: any) => <span key={s} style={{ marginInlineEnd: 8 }}><Tag status={s} /> {num(n, lang)}</span>)}</dd>
            </dl>
          </section>
        </div>
      </div>
    </>
  );
}
