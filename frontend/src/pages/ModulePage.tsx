import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";
import type { Meta } from "../api";
import { useLang } from "../components/common";
import { ModuleRunner } from "../components/ModuleRunner";
import { MODULE_LABEL, tr } from "../format";

const LEADS: Record<string, { en: string; ar: string }> = {
  liquidity: {
    en: "Size the intraday buffer, schedule large payments, and pre-compute where volume goes when a payment provider fails.",
    ar: "حدّد احتياطي السيولة خلال اليوم، وجدول المدفوعات الكبيرة، واحسب مسبقًا وجهة المدفوعات عند تعطل مزود الدفع.",
  },
  credit: {
    en: "Choose which loans to fund, and how much, within budget, risk appetite, concentration and capital limits.",
    ar: "اختر القروض التي تموّلها ومقدارها ضمن الميزانية وشهية المخاطر وحدود التركز ورأس المال.",
  },
  aml: {
    en: "Work the riskiest alerts first. Mandatory reviews are always kept, whatever their score.",
    ar: "عالج التنبيهات الأعلى مخاطرة أولًا. المراجعات الإلزامية تبقى دائمًا مهما كانت درجتها.",
  },
  supervision: {
    en: "Build a 12-month, risk-based inspection calendar that still meets every mandatory cycle.",
    ar: "ابنِ خطة تفتيش لاثني عشر شهرًا قائمة على المخاطر مع الوفاء بكل الدورات الإلزامية.",
  },
};

export default function ModulePage({ meta, section, modules }: { meta: Meta; section: string; modules: string[] }) {
  const { t } = useTranslation();
  const lang = useLang();
  const [search] = useSearchParams();
  const nav = useNavigate();
  const active = search.get("m") && modules.includes(search.get("m")!) ? search.get("m")! : modules[0];
  return (
    <>
      <header className="page-head">
        <h1>{t(`nav.${section}`)}</h1>
        <p className="lead">{LEADS[section][lang]}</p>
      </header>
      {modules.length > 1 && (
        <div className="tabs" role="tablist">
          {modules.map((m) => (
            <button key={m} role="tab" aria-selected={m === active} className={m === active ? "on" : ""}
              onClick={() => nav(`?m=${m}`)}>{tr(MODULE_LABEL, m, lang)}</button>
          ))}
        </div>
      )}
      <ModuleRunner key={active} module={active} fields={meta.forms[active] || []}
        scenarioFilter={active.startsWith("M1") ? (s) => s.shocks.some((x) => ["provider_outage", "payment_spike", "deposit_run"].includes(x.type))
          : active.startsWith("M2") ? (s) => s.shocks.some((x) => ["pd_lgd_shift", "macro_shock"].includes(x.type)) : () => false} />
    </>
  );
}
