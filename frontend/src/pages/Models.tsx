import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../api";
import { DataTable, ErrorNote, Loading, Tag, useLang } from "../components/common";
import { num } from "../format";

export default function Models() {
  const { t } = useTranslation();
  const lang = useLang();
  const [models, setModels] = useState<any[] | null>(null);
  const [mon, setMon] = useState<any[]>([]);
  const [err, setErr] = useState<any>(null);
  const load = () => {
    api("/models").then(setModels).catch(setErr);
    api("/models/monitoring").then(setMon).catch(() => {});
  };
  useEffect(load, []);
  const act = async (m: any, what: string) => {
    setErr(null);
    try {
      await api(`/models/${m.model_id}/versions/${m.version}/${what}`, { method: "POST",
        json: what === "validate" ? { outcome: "approve", report: { summary: "Validated in the QARAR UI" } } : {} });
      load();
    } catch (e) { setErr(e); }
  };
  if (!models) return <Loading />;
  return (
    <>
      <header className="page-head">
        <h1>{t("models.title")}</h1>
        <p className="lead">{t("models.lead")}</p>
      </header>
      <ErrorNote error={err} />
      <div className="sheet">
        <DataTable rows={models} cols={[
          { key: "model_id", label: "ID", render: (m) => <span className="mono">{m.model_id}</span> },
          { key: "version", label: "v" }, { key: "name", label: lang === "ar" ? "الاسم" : "Name" },
          { key: "kind", label: lang === "ar" ? "النوع" : "Kind" }, { key: "role", label: lang === "ar" ? "الدور" : "Role" },
          { key: "status", label: t("run.status"), render: (m) => <Tag status={m.status} /> },
          { key: "act", label: "", render: (m) => ["submitted", "suspended"].includes(m.status)
            ? <button className="btn quiet small" onClick={() => act(m, "validate")}>{t("models.validate")}</button>
            : m.status === "validated" ? <button className="btn quiet small" onClick={() => act(m, "promote")}>{t("models.promote")}</button> : null },
        ]} />
      </div>
      <div className="sheet">
        <div className="row" style={{ marginBottom: 10 }}>
          <h2 style={{ margin: 0 }}>{t("models.monitoring")}</h2>
          <span className="spacer" />
          <button className="btn quiet small" onClick={() => api("/models/monitoring/run", { method: "POST", json: {} }).then(load).catch(setErr)}>
            {t("models.run_cycle")}</button>
        </div>
        <p className="muted small" style={{ marginBottom: 10 }}>{t("models.cycle_hint")}</p>
        <DataTable rows={mon} cols={[
          { key: "model", label: "ID", render: (m) => <span className="mono">{m.model}</span> },
          { key: "metric", label: lang === "ar" ? "المقياس" : "Metric" },
          { key: "value", label: lang === "ar" ? "القيمة" : "Value", num: true, render: (m) => num(m.value, lang, 4) },
          { key: "amber", label: lang === "ar" ? "تنبيه" : "Amber", num: true }, { key: "red", label: lang === "ar" ? "حرج" : "Red", num: true },
          { key: "status", label: t("run.status"), render: (m) => <Tag status={m.status} /> },
        ]} />
      </div>
    </>
  );
}
