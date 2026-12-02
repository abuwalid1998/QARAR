import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { date } from "../format";
import { useLang } from "./common";

type Item = { id: number; kind: string; title_en: string; title_ar: string; link: string | null; created_at: string; read: boolean };

export function Notifications() {
  const { t } = useTranslation();
  const lang = useLang();
  const nav = useNavigate();
  const [data, setData] = useState<{ unread: number; items: Item[] }>({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const load = () => api("/notifications").then(setData).catch(() => {});
  useEffect(() => { load(); const id = setInterval(load, 30_000); return () => clearInterval(id); }, []);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (panel.current && !panel.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  const go = async (n: Item) => {
    await api("/notifications/read", { method: "POST", json: { ids: [n.id] } }).catch(() => {});
    setOpen(false); load();
    if (n.link) nav(n.link);
  };
  return (
    <div className="notif" ref={panel}>
      <button onClick={() => { setOpen(!open); if (!open) load(); }} aria-expanded={open} aria-haspopup="dialog">
        {t("notify.title")}{data.unread > 0 && <span className="badge" aria-label={t("notify.unread", { n: data.unread })}>{data.unread}</span>}
      </button>
      {open && (
        <div className="notif-panel" role="dialog" aria-label={t("notify.title")}>
          <div className="row" style={{ marginBottom: 6 }}>
            <strong>{t("notify.title")}</strong><span className="spacer" />
            {data.unread > 0 && <button className="btn quiet small" onClick={() => api("/notifications/read", { method: "POST", json: {} }).then(load)}>{t("notify.mark_all")}</button>}
          </div>
          {data.items.length === 0 ? <p className="muted small">{t("notify.empty")}</p> : (
            <ul>
              {data.items.slice(0, 20).map((n) => (
                <li key={n.id} className={`${n.read ? "" : "unread"} k-${n.kind}`}>
                  <button onClick={() => go(n)}>
                    <span className="nk">{t(`notify.kinds.${n.kind}`)}</span>
                    <span>{lang === "ar" ? n.title_ar : n.title_en}</span>
                    <span className="muted small">{date(n.created_at, lang)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
