import type { Kpi, Lang } from "./api";

export function locale(lang: Lang) {
  // Arabic UI uses Arabic-Indic digits and Arabic separators (BR-CORE-11)
  return lang === "ar" ? "ar-u-nu-arab" : "en-GB";
}

export function num(v: number, lang: Lang, digits = 2) {
  const abs = Math.abs(v);
  const d = abs >= 1000 ? 0 : abs >= 100 ? 1 : digits;
  return new Intl.NumberFormat(locale(lang), { maximumFractionDigits: d, minimumFractionDigits: 0 }).format(v);
}

const UNIT_AR: Record<string, string> = {
  "USD m": "مليون دولار", "%": "٪", txns: "معاملة", "txns/h": "معاملة/ساعة", h: "ساعة", days: "يوم", prob: "احتمال", "σ": "σ",
};

export function kpiValue(k: Kpi, lang: Lang): string {
  if (typeof k.value === "boolean") return lang === "ar" ? (k.value ? "نعم" : "لا") : k.value ? "yes" : "no";
  if (typeof k.value === "string") return k.value;
  if (k.unit === "prob") return new Intl.NumberFormat(locale(lang), { style: "percent", maximumFractionDigits: 3 }).format(k.value);
  return num(k.value, lang);
}

export function unit(u: string, lang: Lang) {
  if (u === "prob") return "";
  return lang === "ar" ? UNIT_AR[u] ?? u : u;
}

export function date(iso: string | null | undefined, lang: Lang, timeZone?: string) {
  if (!iso) return "";
  return new Intl.DateTimeFormat(lang === "ar" ? "ar-u-nu-arab-ca-gregory" : "en-GB", {
    dateStyle: "medium", timeStyle: "short", ...(timeZone ? { timeZone } : {}),
  }).format(new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z"));
}

export function hijri(iso: string, lang: Lang) {
  // BR-CORE-12: Hijri shown alongside Gregorian
  return new Intl.DateTimeFormat(lang === "ar" ? "ar-u-ca-islamic-umalqura-nu-arab" : "en-u-ca-islamic-umalqura", {
    dateStyle: "medium",
  }).format(new Date(iso));
}

export const MODULE_LABEL: Record<string, { en: string; ar: string }> = {
  "M1.buffer": { en: "Intraday liquidity buffer", ar: "احتياطي السيولة خلال اليوم" },
  "M1.schedule": { en: "Payment release schedule", ar: "جدولة إطلاق المدفوعات" },
  "M1.outage_reroute": { en: "Provider-outage rerouting", ar: "إعادة التوجيه عند انقطاع المزود" },
  "M1.system_heatmap": { en: "System liquidity heat map", ar: "خريطة حرارية لسيولة النظام" },
  "M1.intraday_credit": { en: "Intraday credit & collateral", ar: "الائتمان خلال اليوم والضمانات" },
  "M2.allocation": { en: "Lending allocation", ar: "توزيع الإقراض" },
  "M3.triage": { en: "AML alert triage", ar: "فرز تنبيهات غسل الأموال" },
  "M3.quality_backtest": { en: "Triage quality back-test", ar: "اختبار رجعي لجودة الفرز" },
  "M4.schedule": { en: "Inspection calendar", ar: "خطة التفتيش" },
  "STUDIO.credit_stress": { en: "Macro-to-credit stress", ar: "الضغط الكلي على الائتمان" },
  "STUDIO.deposit_run": { en: "Deposit run", ar: "سحب الودائع" },
  "STUDIO.contagion": { en: "Interbank contagion", ar: "العدوى بين البنوك" },
  "STUDIO.reverse_stress": { en: "Reverse stress test", ar: "اختبار الضغط العكسي" },
};

export const SHOCK_LABEL: Record<string, { en: string; ar: string }> = {
  provider_outage: { en: "Provider outage", ar: "انقطاع مزود" },
  payment_spike: { en: "Payment-volume spike", ar: "ارتفاع حجم المدفوعات" },
  deposit_run: { en: "Deposit run", ar: "سحب الودائع" },
  pd_lgd_shift: { en: "PD / LGD shift", ar: "تحول احتمال التعثر والخسارة" },
  macro_shock: { en: "Macro shock", ar: "صدمة اقتصادية كلية" },
  institution_failure: { en: "Institution failure", ar: "تعثر مؤسسة" },
};

export const STATUS_LABEL: Record<string, { en: string; ar: string }> = {
  draft: { en: "Draft", ar: "مسودة" }, pending: { en: "Pending", ar: "قيد الانتظار" }, approved: { en: "Approved", ar: "معتمدة" },
  amended: { en: "Amended", ar: "معدلة" }, rejected: { en: "Rejected", ar: "مرفوضة" }, confirmed: { en: "Confirmed", ar: "مؤكدة" },
  succeeded: { en: "Succeeded", ar: "نجح" }, failed: { en: "Failed", ar: "فشل" }, infeasible: { en: "Infeasible", ar: "غير ممكن" },
  running: { en: "Running", ar: "قيد التشغيل" }, queued: { en: "Queued", ar: "في الانتظار" }, blocked: { en: "Blocked", ar: "موقوف" },
  production: { en: "Production", ar: "إنتاج" }, validated: { en: "Validated", ar: "معتمد" }, submitted: { en: "Submitted", ar: "مقدم" },
  development: { en: "Development", ar: "تطوير" }, suspended: { en: "Suspended", ar: "موقوف مؤقتًا" },
  accepted: { en: "Accepted", ar: "مقبول" }, quarantined: { en: "Quarantined", ar: "معزول" }, passed: { en: "Passed", ar: "ناجح" },
  warning: { en: "Warning", ar: "تحذير" }, timed_out: { en: "Timed out", ar: "انتهت المهلة" }, retired: { en: "Retired", ar: "متقاعد" },
  green: { en: "Within limits", ar: "ضمن الحدود" }, amber: { en: "Watch", ar: "مراقبة" }, red: { en: "Breach", ar: "تجاوز" },
};

export function tr(map: Record<string, { en: string; ar: string }>, k: string, lang: Lang) {
  return map[k]?.[lang] ?? k;
}
