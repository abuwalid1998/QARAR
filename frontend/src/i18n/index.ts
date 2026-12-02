import i18n from "i18next";
import { initReactI18next } from "react-i18next";

const en = {
  app: { name: "QARAR", tagline: "Predict. Optimize. Decide.", edition_regulator: "Regulator Edition", edition_bank: "Bank Edition" },
  nav: {
    overview: "Overview", liquidity: "Liquidity & payments", credit: "Credit portfolio", aml: "AML triage",
    supervision: "Supervision planning", studio: "Scenario studio", approvals: "Approvals", assistant: "Assistant",
    models: "Models", audit: "Audit trail",
  },
  user: { signed_in_as: "Signed in as", switch: "Switch user", sign_in: "Sign in", sign_out: "Sign out",
    sign_in_title: "Sign in to QARAR", sign_in_lead: "Use your organisation account. Approvers are asked for their second factor." },
  lang: { toggle: "العربية" },
  overview: {
    title: "Decisions on record",
    lead: "The latest result from each module. Every figure comes from a governed run; open it to see the evidence.",
    empty: "No runs yet. Start with the provider-outage drill in Liquidity & payments.",
    open_approvals: "Waiting for approval", none_pending: "Nothing is waiting for approval.",
    chain_ok: "Audit chain intact", chain_broken: "Audit chain broken at event", events: "events",
    runs: "Runs", recommendations: "Recommendations",
  },
  run: {
    parameters: "Limits and parameters", scenario: "Scenario", no_scenario: "Baseline (no shocks)", run: "Run",
    running: "Running", mode: "Mode", interactive: "Interactive (60 s)", batch: "Batch (15 min)",
    paths: "Monte Carlo paths", seed: "Seed", stages: { queued: "Queued", running: "Started", snapshot: "Data snapshot frozen",
      computed: "Optimized and simulated", done: "Done" },
    why: "Why this result", binding: "Binding constraints", sensitivity: "If a limit moved 10%",
    gain: "objective change", invariants_ok: "All invariant checks passed", invariants_fail: "Invariant checks failed",
    reproducibility: "Reproducibility", snapshot: "Snapshot", models: "Model versions", solver: "Solver", gap: "MIP gap",
    submit: "Send for approval", submitted: "Sent for approval", export_xlsx: "Export XLSX", export_csv: "Export CSV",
    pack: "Decision pack (DOCX)", replay: "Re-run and compare", failed: "The run did not complete",
    status: "Status", ask: "Ask the Assistant about this run", details: "Details", choose_module: "Decision",
    blocked: "A critical data-quality check failed, so the run was blocked.",
  },
  approvals: {
    title: "Approvals", lead: "Recommendations prepared by analysts. You approve, amend with a reason, or reject.",
    approve: "Approve", amend: "Amend", reject: "Reject", comment: "Justification",
    comment_hint: "Required to amend or reject (at least 10 characters).", override: "Amended values (JSON)",
    levels: "Sign-off levels", maker: "Prepared by", empty: "No recommendations yet.", all: "All", pending: "Pending",
    decided: "Decided", history: "Approval record",
  },
  studio: {
    title: "Scenario studio", lead: "Build shocks, keep a governed library, and compare up to four runs side by side.",
    library: "Scenario library", new: "New scenario", name: "Name", add_shock: "Add shock", save: "Save as draft",
    compare: "Compare runs", compare_hint: "Pick 2 to 4 finished runs.", compare_btn: "Compare", stress: "Stress engines",
    confirm: "Confirm", approve: "Add to governed library",
  },
  assistant: {
    title: "QARAR Assistant",
    lead: "Ask in Arabic or English. The Assistant calls validated models, cites the run behind every number, and cannot approve anything.",
    placeholder: "e.g. Can the system absorb a 48-hour outage of provider X?", send: "Ask",
    confirm_run: "Confirm and run", draft: "Draft scenario — review before running", verified: "Every number verified against tool results",
    removed: "Removed unsupported statements", examples: "Try",
  },
  models: { title: "Model registry", lead: "Only validated production versions run for recommendations. Challengers run in shadow.",
    monitoring: "Monitoring", validate: "Validate", promote: "Promote" },
  audit: { title: "Audit trail", lead: "Append-only and hash-chained. Each event stores the hash of the one before it.",
    verify: "Verify chain", filter: "Filter by entity or actor" },
  common: { loading: "Loading…", error: "Something went wrong", close: "Close", yes: "yes", no: "no", all: "All" },
};

const ar: typeof en = {
  app: { name: "قرار", tagline: "تنبّأ. حسِّن. قرِّر.", edition_regulator: "إصدار الجهة الرقابية", edition_bank: "إصدار البنوك" },
  nav: {
    overview: "نظرة عامة", liquidity: "السيولة والمدفوعات", credit: "المحفظة الائتمانية", aml: "فرز تنبيهات غسل الأموال",
    supervision: "تخطيط الرقابة", studio: "استوديو السيناريوهات", approvals: "الموافقات", assistant: "المساعد",
    models: "النماذج", audit: "سجل التدقيق",
  },
  user: { signed_in_as: "المستخدم الحالي", switch: "تبديل المستخدم", sign_in: "تسجيل الدخول", sign_out: "تسجيل الخروج",
    sign_in_title: "تسجيل الدخول إلى قرار", sign_in_lead: "استخدم حساب مؤسستك. يُطلب من المعتمِدين العامل الثاني للتحقق." },
  lang: { toggle: "English" },
  overview: {
    title: "القرارات المسجلة",
    lead: "أحدث نتيجة من كل وحدة. كل رقم صادر عن تشغيل محكوم؛ افتحه لترى الأدلة.",
    empty: "لا توجد تشغيلات بعد. ابدأ بتمرين انقطاع مزود الدفع في وحدة السيولة والمدفوعات.",
    open_approvals: "بانتظار الموافقة", none_pending: "لا يوجد ما ينتظر الموافقة.",
    chain_ok: "سلسلة التدقيق سليمة", chain_broken: "انكسرت سلسلة التدقيق عند الحدث", events: "حدث",
    runs: "التشغيلات", recommendations: "التوصيات",
  },
  run: {
    parameters: "الحدود والمعاملات", scenario: "السيناريو", no_scenario: "الأساس (بدون صدمات)", run: "تشغيل",
    running: "قيد التشغيل", mode: "النمط", interactive: "تفاعلي (60 ثانية)", batch: "دفعي (15 دقيقة)",
    paths: "مسارات مونت كارلو", seed: "البذرة", stages: { queued: "في الانتظار", running: "بدأ", snapshot: "تجميد لقطة البيانات",
      computed: "تم التحسين والمحاكاة", done: "اكتمل" },
    why: "لماذا هذه النتيجة", binding: "القيود الملزمة", sensitivity: "لو تغيّر الحد بنسبة 10%",
    gain: "تغير الهدف", invariants_ok: "نجحت جميع فحوص الثوابت", invariants_fail: "فشلت فحوص الثوابت",
    reproducibility: "إمكانية إعادة الإنتاج", snapshot: "اللقطة", models: "إصدارات النماذج", solver: "المحلل", gap: "فجوة الحل",
    submit: "إرسال للموافقة", submitted: "أُرسلت للموافقة", export_xlsx: "تصدير XLSX", export_csv: "تصدير CSV",
    pack: "حزمة القرار (DOCX)", replay: "إعادة التشغيل والمقارنة", failed: "لم يكتمل التشغيل",
    status: "الحالة", ask: "اسأل المساعد عن هذا التشغيل", details: "التفاصيل", choose_module: "القرار",
    blocked: "فشل فحص حرج لجودة البيانات، لذلك تم إيقاف التشغيل.",
  },
  approvals: {
    title: "الموافقات", lead: "توصيات أعدها المحللون. توافق، أو تعدّل مع ذكر السبب، أو ترفض.",
    approve: "موافقة", amend: "تعديل", reject: "رفض", comment: "المبرر",
    comment_hint: "مطلوب عند التعديل أو الرفض (10 أحرف على الأقل).", override: "القيم المعدلة (JSON)",
    levels: "مستويات الاعتماد", maker: "أعدها", empty: "لا توجد توصيات بعد.", all: "الكل", pending: "قيد الانتظار",
    decided: "تم البت", history: "سجل الموافقة",
  },
  studio: {
    title: "استوديو السيناريوهات", lead: "ابنِ الصدمات، واحتفظ بمكتبة محكومة، وقارن حتى أربعة تشغيلات جنبًا إلى جنب.",
    library: "مكتبة السيناريوهات", new: "سيناريو جديد", name: "الاسم", add_shock: "إضافة صدمة", save: "حفظ كمسودة",
    compare: "مقارنة التشغيلات", compare_hint: "اختر من 2 إلى 4 تشغيلات مكتملة.", compare_btn: "قارن", stress: "محركات الضغط",
    confirm: "تأكيد", approve: "إضافة إلى المكتبة المحكومة",
  },
  assistant: {
    title: "مساعد قرار",
    lead: "اسأل بالعربية أو الإنجليزية. يستدعي المساعد نماذج معتمدة، ويذكر التشغيل وراء كل رقم، ولا يستطيع الموافقة على أي شيء.",
    placeholder: "مثال: هل يتحمل النظام توقف المزود X لمدة 48 ساعة؟", send: "اسأل",
    confirm_run: "تأكيد وتشغيل", draft: "مسودة سيناريو — راجعها قبل التشغيل", verified: "تم التحقق من كل رقم مقابل نتائج الأدوات",
    removed: "حُذفت عبارات غير مدعومة", examples: "جرّب",
  },
  models: { title: "سجل النماذج", lead: "لا تعمل للتوصيات إلا الإصدارات المعتمدة في الإنتاج. النماذج المنافسة تعمل في الظل.",
    monitoring: "المراقبة", validate: "اعتماد", promote: "ترقية" },
  audit: { title: "سجل التدقيق", lead: "سجل إلحاقي فقط ومتسلسل بالتجزئة. كل حدث يخزن تجزئة الحدث السابق.",
    verify: "تحقق من السلسلة", filter: "تصفية حسب الكيان أو المستخدم" },
  common: { loading: "جارٍ التحميل…", error: "حدث خطأ", close: "إغلاق", yes: "نعم", no: "لا", all: "الكل" },
};

const saved = (() => { try { return localStorage.getItem("qarar.lang"); } catch { return null; } })();

i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, ar: { translation: ar } },
  lng: saved === "ar" ? "ar" : "en",
  fallbackLng: "en",
  interpolation: { escapeValue: false },
});

export function applyDirection(lng: string) {
  document.documentElement.lang = lng;
  document.documentElement.dir = lng === "ar" ? "rtl" : "ltr";
  try { localStorage.setItem("qarar.lang", lng); } catch { /* storage unavailable */ }
}

applyDirection(i18n.language);
i18n.on("languageChanged", applyDirection);

export default i18n;
