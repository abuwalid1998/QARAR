import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { api, currentUser, type Meta, setCurrentUser } from "./api";
import { authMode, configureAuth, handleCallback, login, logout, signedIn } from "./auth";
import { Loading } from "./components/common";
import { Notifications } from "./components/Notifications";
import Approvals from "./pages/Approvals";
import Assistant from "./pages/Assistant";
import Audit from "./pages/Audit";
import Data from "./pages/Data";
import Models from "./pages/Models";
import ModulePage from "./pages/ModulePage";
import Overview from "./pages/Overview";
import Schedules from "./pages/Schedules";
import Studio from "./pages/Studio";

export default function App() {
  const { t, i18n } = useTranslation();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [user, setUser] = useState(currentUser());
  const [me, setMe] = useState<{ display_name: string } | null>(null);
  const [authErr, setAuthErr] = useState<string | null>(null);
  const nav = useNavigate();
  useEffect(() => {
    api<Meta>("/meta").then(async (m) => {
      configureAuth(m.auth);
      if (m.auth.mode === "oidc" && window.location.pathname === "/auth/callback") {
        try { nav(await handleCallback(), { replace: true }); } catch (e: any) { setAuthErr(e.message); }
      }
      setMeta(m);
      if (signedIn()) api("/auth/me").then(setMe).catch(() => {});
    }).catch(() => setMeta(null));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const allowed = (m: string) => !meta?.edition_modules || meta.edition_modules.includes(m);
  const switchUser = (u: string) => { setCurrentUser(u); setUser(u); window.location.reload(); };
  const edition = meta?.edition === "bank" ? t("app.edition_bank") : meta?.edition === "regulator" ? t("app.edition_regulator") : t("app.edition_all");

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
          {allowed("M2.allocation") && <NavLink to="/credit">{t("nav.credit")}</NavLink>}
          <NavLink to="/aml">{t("nav.aml")}</NavLink>
          {allowed("M4.schedule") && <NavLink to="/supervision">{t("nav.supervision")}</NavLink>}
          <NavLink to="/studio">{t("nav.studio")}</NavLink>
          <div className="group">{i18n.language === "ar" ? "الحوكمة" : "Governance"}</div>
          <NavLink to="/approvals">{t("nav.approvals")}</NavLink>
          <NavLink to="/schedules">{t("nav.schedules")}</NavLink>
          <NavLink to="/data">{t("nav.data")}</NavLink>
          <NavLink to="/assistant">{t("nav.assistant")}</NavLink>
          <NavLink to="/models">{t("nav.models")}</NavLink>
          <NavLink to="/audit">{t("nav.audit")}</NavLink>
        </nav>
        <div className="rail-foot">
          {meta && signedIn() && <Notifications />}
          <button onClick={() => i18n.changeLanguage(i18n.language === "ar" ? "en" : "ar")} lang={i18n.language === "ar" ? "en" : "ar"}>
            {t("lang.toggle")}
          </button>
          {authMode() === "oidc" ? (
            <div className="small" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span>{t("user.signed_in_as")}: {me?.display_name ?? "…"}</span>
              <button onClick={logout}>{t("user.sign_out")}</button>
            </div>
          ) : (
            <label className="small" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              {t("user.signed_in_as")}
              <select value={user} onChange={(e) => switchUser(e.target.value)}>
                {(meta?.dev_users ?? [{ username: user, display_name: user, roles: [] }]).map((u) => (
                  <option key={u.username} value={u.username}>{u.display_name}</option>
                ))}
              </select>
            </label>
          )}
          {meta && <span className="small" style={{ opacity: 0.6 }}>v{meta.version}</span>}
        </div>
      </aside>
      <main id="main">
        {authErr ? <div className="notice bad" role="alert">{authErr}</div> : !meta ? <Loading /> : !signedIn() ? (
          <div className="page-head">
            <h1>{t("user.sign_in_title")}</h1>
            <p className="lead">{t("user.sign_in_lead")}</p>
            <button className="btn" style={{ marginTop: 16 }} onClick={() => login()}>{t("user.sign_in")}</button>
          </div>
        ) : (
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/liquidity" element={<ModulePage meta={meta} section="liquidity" modules={["M1.outage_reroute", "M1.system_heatmap", "M1.intraday_credit", "M1.buffer", "M1.schedule"].filter(allowed)} />} />
            <Route path="/credit" element={<ModulePage meta={meta} section="credit" modules={["M2.allocation"]} />} />
            <Route path="/aml" element={<ModulePage meta={meta} section="aml" modules={["M3.triage", "M3.quality_backtest"]} />} />
            <Route path="/supervision" element={<ModulePage meta={meta} section="supervision" modules={["M4.schedule"]} />} />
            <Route path="/studio" element={<Studio meta={meta} />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="/schedules" element={<Schedules />} />
            <Route path="/data" element={<Data />} />
            <Route path="/assistant" element={<Assistant />} />
            <Route path="/models" element={<Models />} />
            <Route path="/audit" element={<Audit />} />
          </Routes>
        )}
      </main>
    </div>
  );
}
