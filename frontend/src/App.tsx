import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Route, Routes } from "react-router-dom";
import { api, currentUser, type Meta, setCurrentUser } from "./api";
import { Loading } from "./components/common";
import Approvals from "./pages/Approvals";
import Assistant from "./pages/Assistant";
import Audit from "./pages/Audit";
import Models from "./pages/Models";
import ModulePage from "./pages/ModulePage";
import Overview from "./pages/Overview";
import Studio from "./pages/Studio";

export default function App() {
  const { t, i18n } = useTranslation();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [user, setUser] = useState(currentUser());
  useEffect(() => { api<Meta>("/meta").then(setMeta).catch(() => setMeta(null)); }, []);

  const switchUser = (u: string) => { setCurrentUser(u); setUser(u); window.location.reload(); };
  const edition = meta?.edition === "bank" ? t("app.edition_bank") : t("app.edition_regulator");

  return (
    <div className="shell">
      <aside className="rail" aria-label="Primary">
        <div className="brand">
          <img className="brand-mark" src="/qarar.svg" alt="" />
          <div>
            <div className="brand-name">{t("app.name")}</div>
            <div className="brand-tag">{t("app.tagline")}</div>
          </div>
        </div>
        <div className="edition">{edition}</div>
        <nav>
          <NavLink to="/" end>{t("nav.overview")}</NavLink>
          <div className="group">{i18n.language === "ar" ? "وحدات القرار" : "Decision modules"}</div>
          <NavLink to="/liquidity">{t("nav.liquidity")}</NavLink>
          <NavLink to="/credit">{t("nav.credit")}</NavLink>
          <NavLink to="/aml">{t("nav.aml")}</NavLink>
          <NavLink to="/supervision">{t("nav.supervision")}</NavLink>
          <NavLink to="/studio">{t("nav.studio")}</NavLink>
          <div className="group">{i18n.language === "ar" ? "الحوكمة" : "Governance"}</div>
          <NavLink to="/approvals">{t("nav.approvals")}</NavLink>
          <NavLink to="/assistant">{t("nav.assistant")}</NavLink>
          <NavLink to="/models">{t("nav.models")}</NavLink>
          <NavLink to="/audit">{t("nav.audit")}</NavLink>
        </nav>
        <div className="rail-foot">
          <button onClick={() => i18n.changeLanguage(i18n.language === "ar" ? "en" : "ar")} lang={i18n.language === "ar" ? "en" : "ar"}>
            {t("lang.toggle")}
          </button>
          <label className="small" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {t("user.signed_in_as")}
            <select value={user} onChange={(e) => switchUser(e.target.value)}>
              {(meta?.dev_users ?? [{ username: user, display_name: user, roles: [] }]).map((u) => (
                <option key={u.username} value={u.username}>{u.display_name}</option>
              ))}
            </select>
          </label>
          {meta && <span className="small" style={{ opacity: 0.6 }}>v{meta.version}</span>}
        </div>
      </aside>
      <main id="main">
        {!meta ? <Loading /> : (
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/liquidity" element={<ModulePage meta={meta} section="liquidity" modules={["M1.outage_reroute", "M1.buffer", "M1.schedule"]} />} />
            <Route path="/credit" element={<ModulePage meta={meta} section="credit" modules={["M2.allocation"]} />} />
            <Route path="/aml" element={<ModulePage meta={meta} section="aml" modules={["M3.triage"]} />} />
            <Route path="/supervision" element={<ModulePage meta={meta} section="supervision" modules={["M4.schedule"]} />} />
            <Route path="/studio" element={<Studio meta={meta} />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="/assistant" element={<Assistant />} />
            <Route path="/models" element={<Models />} />
            <Route path="/audit" element={<Audit />} />
          </Routes>
        )}
      </main>
    </div>
  );
}
