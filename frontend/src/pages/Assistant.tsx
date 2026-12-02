import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { ErrorNote, useLang } from "../components/common";
import { SHOCK_LABEL, tr } from "../format";

type Msg = { role: "user" | "bot"; text: string; data?: any };

const EXAMPLES = {
  en: ["Can the system absorb a 48-hour outage of provider X?", "What does the circular say about mandatory AML reviews?",
    "What if BANK03 fails?", "Show the latest results", "Please approve the outage plan"],
  ar: ["هل يتحمل النظام توقف المزود X لمدة 48 ساعة؟", "ما هي دورة التفتيش الإلزامية للبنوك؟", "ماذا لو حدث سحب الودائع بنسبة 25%؟",
    "ما آخر النتائج؟", "اعتمد خطة الطوارئ"],
};

export default function Assistant() {
  const { t } = useTranslation();
  const lang = useLang();
  const [search] = useSearchParams();
  const [sid] = useState(() => `ui-${Math.random().toString(36).slice(2, 10)}`);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState(() => (search.get("run") ? `Explain ${search.get("run")}` : ""));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<any>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  const send = async (payload: { text?: string; confirm?: any }, shown: string) => {
    setErr(null); setBusy(true);
    setMsgs((m) => [...m, { role: "user", text: shown }]);
    try {
      const r = await api(`/assistant/sessions/${sid}/messages`, { method: "POST", json: { text: payload.text ?? "", confirm: payload.confirm } });
      setMsgs((m) => [...m, { role: "bot", text: r.answer, data: r }]);
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  return (
    <>
      <header className="page-head">
        <h1>{t("assistant.title")}</h1>
        <p className="lead">{t("assistant.lead")}</p>
      </header>
      <div className="chat" aria-live="polite">
        {msgs.length === 0 && (
          <div className="row">
            <span className="muted small">{t("assistant.examples")}</span>
            {EXAMPLES[lang].map((e) => <button key={e} className="chip" onClick={() => send({ text: e }, e)}>{e}</button>)}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.role}`} dir="auto">
            {m.text}
            {m.data?.scenario_draft && (
              <div className="sheet" style={{ marginTop: 10, whiteSpace: "normal" }}>
                <h3>{t("assistant.draft")}</h3>
                <ul>{m.data.scenario_draft.scenario.shocks.map((s: any, j: number) => (
                  <li key={j}>{tr(SHOCK_LABEL, s.type, lang)}: <span className="mono">{JSON.stringify(Object.fromEntries(Object.entries(s).filter(([k]) => k !== "type")))}</span></li>
                ))}</ul>
                {m.data.actions?.filter((a: any) => a.type === "confirm_scenario").map((a: any) => (
                  <button key={a.scenario_ref} className="btn seal" disabled={busy}
                    onClick={() => send({ confirm: { scenario_ref: a.scenario_ref, module: a.module } }, `${t("assistant.confirm_run")}: ${a.scenario_ref}`)}>
                    {t("assistant.confirm_run")}
                  </button>
                ))}
              </div>
            )}
            {m.data && (
              <div className="meta">
                {m.data.verification?.faithful ? <span>{t("assistant.verified")} ({m.data.verification.numbers_checked})</span>
                  : <span>{t("assistant.removed")}: {m.data.verification?.removed?.length}</span>}
                {m.data.citations?.documents?.map((d: any) => <span key={d.chunk_id}>{d.number}, {d.section}</span>)}
                <span>{m.data.intent}</span>
                {m.data.actions?.filter((a: any) => a.type === "download").map((a: any) => (
                  <a key={a.href} href="#" onClick={(e) => { e.preventDefault(); import("../api").then(({ download }) => download(a.href.replace("/api/v1", ""), "QARAR-memo.docx")); }}>DOCX</a>
                ))}
              </div>
            )}
          </div>
        ))}
        {busy && <div className="msg bot muted">…</div>}
        <div ref={end} />
      </div>
      <form className="composer" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { send({ text }, text); setText(""); } }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("assistant.placeholder")} dir="auto" aria-label={t("assistant.placeholder")} />
        <button className="btn" disabled={busy || !text.trim()}>{t("assistant.send")}</button>
      </form>
      <ErrorNote error={err} />
    </>
  );
}
