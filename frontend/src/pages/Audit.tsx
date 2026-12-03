import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../api";
import { DataTable, ErrorNote, Loading, useLang } from "../components/common";
import { date, num } from "../format";

export default function Audit() {
  const { t } = useTranslation();
  const lang = useLang();
  const [events, setEvents] = useState<any[] | null>(null);
  const [q, setQ] = useState("");
  const [chain, setChain] = useState<any>(null);
  const [anchors, setAnchors] = useState<any>(null);
  const [err, setErr] = useState<any>(null);
  useEffect(() => {
    api("/audit/events?limit=500").then(setEvents).catch(setErr);
    api("/audit/anchors").then(setAnchors).catch(() => {});
  }, []);
  if (err) return (<><header className="page-head"><h1>{t("audit.title")}</h1></header><ErrorNote error={err} />
    <p className="muted" style={{ marginTop: 10 }}>{lang === "ar" ? "بدّل إلى مستخدم بدور المدقق." : "Switch to a user with the auditor role (Lina)."}</p></>);
  if (!events) return <Loading />;
  const shown = q ? events.filter((e) => `${e.entity_id} ${e.actor} ${e.action}`.toLowerCase().includes(q.toLowerCase())) : events;
  return (
    <>
      <header className="page-head">
        <h1>{t("audit.title")}</h1>
        <p className="lead">{t("audit.lead")}</p>
      </header>
      <div className="row" style={{ marginBottom: 14 }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("audit.filter")} aria-label={t("audit.filter")} style={{ minWidth: 280 }} />
        <span className="spacer" />
        <button className="btn quiet" onClick={() => api("/audit/verify").then(setChain).catch(setErr)}>{t("audit.verify")}</button>
        {chain && <span className={`notice ${chain.valid ? "ok" : "bad"}`}>
          {chain.valid ? `${t("overview.chain_ok")}: ${num(chain.events_checked, lang)} ${t("overview.events")}` : `${t("overview.chain_broken")} ${chain.broken_at_seq}`}
        </span>}
      </div>
      {anchors && (
        <div className="sheet" style={{ marginBottom: 18 }}>
          <h2>{t("audit.anchors")}</h2>
          <p className="muted small" style={{ marginBottom: 10 }}>{t("audit.anchors_hint")}</p>
          {anchors.anchors.length === 0 ? <p className="muted">{t("audit.no_anchors")}</p> : (
            <DataTable rows={[...anchors.anchors].reverse()} max={14} cols={[
              { key: "day", label: lang === "ar" ? "اليوم" : "Day" },
              { key: "events", label: lang === "ar" ? "الأحداث" : "Events", num: true },
              { key: "signature_valid", label: lang === "ar" ? "التوقيع" : "Signature" },
              { key: "linked", label: lang === "ar" ? "مرتبط بالسابق" : "Linked" },
              { key: "chain_matches", label: lang === "ar" ? "يطابق السلسلة" : "Chain matches" },
              { key: "valid", label: t("run.status"), render: (a: any) => <span className={`tag ${a.valid ? "green" : "red"}`}>{a.valid ? "✓" : "✗"}</span> },
            ]} />
          )}
        </div>
      )}
      <div className="sheet">
        <DataTable rows={shown} max={300} cols={[
          { key: "seq", label: "#", num: true, render: (e) => e.seq },
          { key: "ts", label: lang === "ar" ? "الوقت" : "Time", render: (e) => date(e.ts, lang) },
          { key: "actor", label: lang === "ar" ? "المستخدم" : "Actor" },
          { key: "action", label: lang === "ar" ? "الإجراء" : "Action", render: (e) => <span className="mono">{e.action}</span> },
          { key: "entity_id", label: lang === "ar" ? "الكيان" : "Entity", render: (e) => <span className="mono">{e.entity_id}</span> },
          { key: "hash", label: "Hash", render: (e) => <span className="mono muted">{e.hash.slice(0, 12)}</span> },
        ]} />
      </div>
    </>
  );
}
