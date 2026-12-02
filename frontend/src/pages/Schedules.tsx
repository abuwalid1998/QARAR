import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, currentUser } from "../api";
import { DataTable, ErrorNote, Loading, useLang } from "../components/common";
import { date, MODULE_LABEL, tr } from "../format";

const MODULES = Object.keys(MODULE_LABEL);
const ROUTE: Record<string, string> = { M1: "/liquidity", M2: "/credit", M3: "/aml", M4: "/supervision", STUDIO: "/studio" };
const DOW = {
  en: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
  ar: ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
};

function Calendar() {
  const lang = useLang();
  const { t } = useTranslation();
  const now = new Date();
  const [ym, setYm] = useState({ y: now.getFullYear(), m: now.getMonth() + 1 });
  const [cal, setCal] = useState<any>(null);
  useEffect(() => { api(`/calendar?year=${ym.y}&month=${ym.m}`).then(setCal).catch(() => setCal(null)); }, [ym]);
  const shift = (k: number) => setYm(({ y, m }) => { const d = new Date(y, m - 1 + k, 1); return { y: d.getFullYear(), m: d.getMonth() + 1 }; });
  if (!cal) return <Loading />;
  const lead = (cal.days[0].weekday + 7) % 7; // Monday-first grid
  const title = new Intl.DateTimeFormat(lang === "ar" ? "ar-u-nu-arab" : "en-GB", { month: "long", year: "numeric" })
    .format(new Date(ym.y, ym.m - 1, 1));
  return (
    <div className="sheet">
      <div className="row" style={{ marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>{t("schedules.calendar")}</h2>
        <span className="spacer" />
        <button className="btn quiet small" onClick={() => shift(-1)} aria-label="previous month">‹</button>
        <strong>{title}</strong>
        <button className="btn quiet small" onClick={() => shift(1)} aria-label="next month">›</button>
      </div>
      <div className="cal">
        {DOW[lang].map((d) => <div key={d} className="cal-h">{d}</div>)}
        {Array.from({ length: lead }, (_, i) => <div key={`x${i}`} />)}
        {cal.days.map((d: any) => (
          <div key={d.date} className={`cal-d${d.business_day ? "" : d.holiday ? " hol" : " off"}`}
            title={d.holiday ? d.holiday[lang] : undefined}>
            <span className="g">{new Intl.NumberFormat(lang === "ar" ? "ar-u-nu-arab" : "en").format(Number(d.date.slice(8)))}</span>
            <span className="h">{lang === "ar" ? d.hijri.ar.split(" ").slice(0, 2).join(" ") : `${d.hijri.day} ${d.hijri.en.split(" ")[1]}`}</span>
            {d.holiday && <span className="n">{d.holiday[lang]}</span>}
          </div>
        ))}
      </div>
      <p className="muted small" style={{ marginTop: 8 }}>
        {t("schedules.cal_note", { n: cal.business_days, tz: cal.timezone, hours: cal.payment_hours.join("–") })}
      </p>
    </div>
  );
}

export default function Schedules() {
  const { t } = useTranslation();
  const lang = useLang();
  const [rows, setRows] = useState<any[] | null>(null);
  const [err, setErr] = useState<any>(null);
  const [form, setForm] = useState<any>({ name: "", module: "M1.buffer", frequency: "daily", at_time: "07:00", weekday: 0,
    day_of_month: 0, business_days_only: true, send_report: true, recipients: "role:approver" });
  const load = () => api("/schedules").then(setRows).catch(setErr);
  useEffect(() => { load(); }, []);

  const act = async (fn: () => Promise<any>) => { setErr(null); try { await fn(); load(); } catch (e) { setErr(e); } };
  const create = () => act(() => api("/schedules", { method: "POST", json: {
    ...form, weekday: form.frequency === "weekly" ? Number(form.weekday) : null,
    day_of_month: form.frequency === "monthly" ? Number(form.day_of_month) : null,
    recipients: form.recipients.split(",").map((x: string) => x.trim()).filter(Boolean) } }));

  const when = (r: any) => {
    const at = r.at_time;
    if (r.frequency === "daily") return t("schedules.daily_at", { at });
    if (r.frequency === "weekly") return t("schedules.weekly_at", { day: DOW[lang][r.weekday], at });
    return r.day_of_month ? t("schedules.monthly_day", { d: r.day_of_month, at }) : t("schedules.monthly_first", { at });
  };

  return (
    <>
      <header className="page-head">
        <h1>{t("schedules.title")}</h1>
        <p className="lead">{t("schedules.lead")}</p>
      </header>
      <ErrorNote error={err} />
      <div className="grid-2">
        <div className="stack">
          <div className="sheet">
            {!rows ? <Loading /> : (
              <DataTable rows={rows} cols={[
                { key: "name", label: t("studio.name"), render: (r) => <>{r.name}<div className="muted small">{tr(MODULE_LABEL, r.module, lang)}</div></> },
                { key: "when", label: t("schedules.when"), render: (r) => <>{when(r)}{r.business_days_only && <div className="muted small">{t("schedules.business_only")}</div>}</> },
                { key: "next", label: t("schedules.next"), render: (r) => r.enabled ? <>{date(r.next_run_at, lang, r.timezone)}<div className="muted small">{r.timezone}</div></> : "—" },
                { key: "last", label: t("schedules.last"), render: (r) => r.last_run_id
                  ? <Link to={`${ROUTE[r.module.split(".")[0]]}?m=${r.module}&run=${r.last_run_id}`}>{date(r.last_run_at, lang, r.timezone)}</Link> : "—" },
                { key: "owner", label: t("approvals.maker") },
                { key: "act", label: "", render: (r) => r.owner === currentUser() ? (
                  <div className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
                    <button className="btn quiet small" onClick={() => act(() => api(`/schedules/${r.id}`, { method: "PATCH", json: { enabled: !r.enabled } }))}>
                      {r.enabled ? t("schedules.pause") : t("schedules.resume")}</button>
                    <button className="btn quiet small" onClick={() => act(() => api(`/schedules/${r.id}/fire`, { method: "POST", json: {} }))}>{t("schedules.run_now")}</button>
                  </div>) : (r.enabled ? <span className="tag green">{t("schedules.active")}</span> : <span className="tag">{t("schedules.paused")}</span>) },
              ]} />
            )}
          </div>
          <Calendar />
        </div>
        <div className="sheet">
          <h2>{t("schedules.new")}</h2>
          <div className="stack" style={{ gap: 10 }}>
            <label className="field">{t("studio.name")}<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className="field">{t("run.choose_module")}
              <select value={form.module} onChange={(e) => setForm({ ...form, module: e.target.value })}>
                {MODULES.map((m) => <option key={m} value={m}>{tr(MODULE_LABEL, m, lang)}</option>)}
              </select></label>
            <div className="fields">
              <label className="field">{t("schedules.frequency")}
                <select value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })}>
                  <option value="daily">{t("schedules.f_daily")}</option>
                  <option value="weekly">{t("schedules.f_weekly")}</option>
                  <option value="monthly">{t("schedules.f_monthly")}</option>
                </select></label>
              <label className="field">{t("schedules.time")}<input type="time" value={form.at_time} onChange={(e) => setForm({ ...form, at_time: e.target.value })} /></label>
              {form.frequency === "weekly" && (
                <label className="field">{t("schedules.weekday")}
                  <select value={form.weekday} onChange={(e) => setForm({ ...form, weekday: e.target.value })}>
                    {DOW[lang].map((d, i) => <option key={d} value={i}>{d}</option>)}
                  </select></label>)}
              {form.frequency === "monthly" && (
                <label className="field">{t("schedules.day")}
                  <select value={form.day_of_month} onChange={(e) => setForm({ ...form, day_of_month: e.target.value })}>
                    <option value={0}>{t("schedules.first_bd")}</option>
                    {Array.from({ length: 28 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
                  </select></label>)}
            </div>
            <label className="row"><input type="checkbox" checked={form.business_days_only} onChange={(e) => setForm({ ...form, business_days_only: e.target.checked })} />{t("schedules.business_only")}</label>
            <label className="row"><input type="checkbox" checked={form.send_report} onChange={(e) => setForm({ ...form, send_report: e.target.checked })} />{t("schedules.send_report")}</label>
            <label className="field">{t("schedules.recipients")}
              <input value={form.recipients} onChange={(e) => setForm({ ...form, recipients: e.target.value })} />
              <span className="muted small">{t("schedules.recipients_hint")}</span></label>
            <div className="row"><span className="spacer" /><button className="btn" disabled={form.name.length < 3} onClick={create}>{t("schedules.create")}</button></div>
          </div>
        </div>
      </div>
    </>
  );
}
