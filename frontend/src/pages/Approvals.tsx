import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Recommendation } from "../api";
import { Decision, ErrorNote, Ledger, Loading, Tag, useLang } from "../components/common";
import { date, MODULE_LABEL, tr } from "../format";

const ROUTE: Record<string, string> = { M1: "/liquidity", M2: "/credit", M3: "/aml", M4: "/supervision", STUDIO: "/studio" };

export default function Approvals() {
  const { t } = useTranslation();
  const lang = useLang();
  const [recs, setRecs] = useState<Recommendation[] | null>(null);
  const [filter, setFilter] = useState("pending");
  const [search, setSearch] = useSearchParams();
  const [comment, setComment] = useState("");
  const [override, setOverride] = useState("");
  const [err, setErr] = useState<any>(null);
  const load = () => api<Recommendation[]>("/recommendations").then(setRecs).catch(setErr);
  useEffect(() => { load(); }, []);
  if (!recs) return <Loading />;
  const shown = recs.filter((r) => filter === "all" || (filter === "pending" ? r.status === "pending" : !["pending", "draft"].includes(r.status)));
  const sel = recs.find((r) => r.id === search.get("rec")) || shown[0];

  const decide = async (decision: string) => {
    setErr(null);
    try {
      let ov = null;
      if (decision === "amend") ov = override ? JSON.parse(override) : null;
      await api(`/recommendations/${sel!.id}/decision`, { method: "POST", json: { decision, comment, override: ov } });
      setComment(""); setOverride(""); load();
    } catch (e) { setErr(e); }
  };

  return (
    <>
      <header className="page-head">
        <h1>{t("approvals.title")}</h1>
        <p className="lead">{t("approvals.lead")}</p>
      </header>
      <div className="tabs" role="tablist">
        {(["pending", "decided", "all"] as const).map((f) => (
          <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>{t(`approvals.${f}`)}</button>
        ))}
      </div>
      {shown.length === 0 ? <p className="muted">{t("approvals.empty")}</p> : (
        <div className="grid-2">
          <div className="sheet">
            <table>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.id} className="clickable" tabIndex={0} onClick={() => setSearch({ rec: r.id })}
                    onKeyDown={(e) => e.key === "Enter" && setSearch({ rec: r.id })}
                    style={sel?.id === r.id ? { background: "var(--teal-wash)" } : undefined}>
                    <td>{r.title}<div className="muted small">{tr(MODULE_LABEL, r.module, lang)}; {r.maker}; {date(r.submitted_at || r.created_at, lang)}</div></td>
                    <td className="num"><Tag status={r.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {sel && (
            <div className="sheet">
              <Decision headline={sel.summary.headline} cite={<>
                <span className="mono">[run:{sel.run_id}]</span>
                <Link to={`${ROUTE[sel.module.split(".")[0]]}?${sel.module.startsWith("M1") ? `m=${sel.module}&` : ""}run=${sel.run_id}`}>{t("run.details")}</Link>
              </>} />
              <Ledger kpis={sel.summary.kpis.slice(0, 4)} />
              <dl className="kv" style={{ marginBottom: 14 }}>
                <dt>{t("approvals.maker")}</dt><dd>{sel.maker}</dd>
                <dt>{t("approvals.levels")}</dt><dd>{sel.levels_done} / {sel.levels_required}</dd>
                <dt>{t("run.status")}</dt><dd><Tag status={sel.status} /></dd>
              </dl>
              {sel.approvals.length > 0 && (<>
                <h3>{t("approvals.history")}</h3>
                <ul>{sel.approvals.map((a) => (
                  <li key={a.level}>{a.level}. <b>{t(`approvals.${a.decision}`)}</b> — {a.approver}, {date(a.decided_at, lang)}{a.comment && `: ${a.comment}`}
                    {a.override && <span className="mono"> {JSON.stringify(a.override)}</span>}</li>))}</ul>
              </>)}
              {sel.status === "pending" && (
                <div className="stack" style={{ gap: 10, marginTop: 10 }}>
                  <label className="field">{t("approvals.comment")}
                    <textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} aria-describedby="c-hint" />
                    <span id="c-hint" className="muted small">{t("approvals.comment_hint")}</span>
                  </label>
                  <label className="field">{t("approvals.override")}
                    <input className="mono" value={override} onChange={(e) => setOverride(e.target.value)} placeholder='{"el_max": 0.5}' />
                  </label>
                  <div className="row">
                    <button className="btn seal" onClick={() => decide("approve")}>{t("approvals.approve")}</button>
                    <button className="btn quiet" onClick={() => decide("amend")}>{t("approvals.amend")}</button>
                    <button className="btn danger" onClick={() => decide("reject")}>{t("approvals.reject")}</button>
                  </div>
                </div>
              )}
              <ErrorNote error={err} />
            </div>
          )}
        </div>
      )}
    </>
  );
}
