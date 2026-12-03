import i18n from "i18next";
import { initReactI18next } from "react-i18next";

const en = {
  app: { name: "QARAR", tagline: "Predict. Optimize. Decide.", edition_regulator: "Regulator Edition", edition_bank: "Bank Edition", edition_all: "Development build: all modules" },
  nav: {
    overview: "Overview", liquidity: "Liquidity & payments", credit: "Credit portfolio", aml: "AML triage",
    supervision: "Supervision planning", studio: "Scenario studio", approvals: "Approvals", assistant: "Assistant",
    models: "Models", audit: "Audit trail", schedules: "Schedules", data: "Data",
  },
  data: {
    title: "Data", lead: "Load data from files, read-only database extracts or REST feeds. Customer identifiers are pseudonymised, every load is quality-checked, and a load that fails a critical check is quarantined and cannot feed a run.",
    loads: "Loads", empty: "No data loaded yet. Upload a file or pull a source.", when: "When", source: "Source", entity: "Entity", rows: "Rows",
    failures: "Critical failures", detail: "Load", accepted: "Accepted: all critical checks passed.",
    quarantined: "Quarantined: a critical check failed. Fix the source data and load it again.",
    rule: "Rule", kind: "Kind", column: "Column", critical: "Critical", result: "Result", detail_col: "Detail", lineage: "Lineage",
    file: "File", batch: "Load batch", transform: "Transformation", pseudonymised: "Pseudonymised fields",
    upload: "Upload a file", formats: "CSV, XLSX, JSON or ISO 20022 XML (pacs.008, pacs.009, camt.053).", control_total: "Control total (optional)",
    control_column: "Column to reconcile", upload_btn: "Upload and check", sources: "Sources", pull: "Pull now", query: "SELECT extract",
    sql_hint: "Read-only: one SELECT statement. The connection comes from QARAR_SOURCE_{{name}}_URL, provisioned by the platform team.",
    records_path: "Records path", rest_hint: "GET only, HTTPS, and the host must be on the platform's allow-list.", add_source: "Add source",
  },
  schedules: {
    title: "Schedules", lead: "Recurring runs and reports. Each run starts as its owner, on business days only if you choose, and lands as a draft for approval.",
    calendar: "Business calendar", cal_note: "{{n}} business days this month. Times in {{tz}}; payment systems open {{hours}}.",
    when: "When", next: "Next run", last: "Last run", pause: "Pause", resume: "Resume", run_now: "Run now", active: "Active", paused: "Paused",
    new: "New schedule", frequency: "Frequency", time: "Time", weekday: "Day", day: "Day of month", first_bd: "First business day",
    f_daily: "Daily", f_weekly: "Weekly", f_monthly: "Monthly", business_only: "Business days only", send_report: "E-mail the decision pack",
    recipients: "Recipients", recipients_hint: "Usernames or role:approver, separated by commas.", create: "Create schedule",
    daily_at: "Daily at {{at}}", weekly_at: "Every {{day}} at {{at}}", monthly_day: "Monthly on day {{d}} at {{at}}", monthly_first: "First business day at {{at}}",
  },
  notify: { title: "Notifications", empty: "You're all caught up.", mark_all: "Mark all read", unread: "{{n}} unread",
    kinds: { run_completed: "Run finished", approval_request: "Approval request", decision: "Decision", report_ready: "Scheduled report", threshold_breach: "Threshold breach" } },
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
    pack: "Decision pack (DOCX)", pack_pdf: "Decision pack (PDF)", replay: "Re-run and compare", failed: "The run did not complete",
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
    monitoring: "Monitoring", validate: "Validate", promote: "Promote", run_cycle: "Run monitoring now",
    cycle_hint: "Runs daily at 06:15. Amber or red readings alert validators; a red reading demotes the model to its last validated version, and the demoted version must be re-validated." },
  audit: { title: "Audit trail", lead: "Append-only and hash-chained. Each event stores the hash of the one before it.",
    verify: "Verify chain", filter: "Filter by entity or actor", anchors: "Daily WORM anchors",
    anchors_hint: "Each night the chain's head hash is signed and written to write-once storage. A chain rewritten after anchoring no longer matches.",
    no_anchors: "No anchors yet; the first is written at 23:55." },
  common: { loading: "Loading…", error: "Something went wrong", close: "Close", yes: "yes", no: "no", all: "All" },
};

const ar: typeof en = {
  app: { name: "قرار", tagline: "تنبّأ. حسِّن. قرِّر.", edition_regulator: "إصدار الجهة الرقابية", edition_bank: "إصدار البنوك", edition_all: "نسخة التطوير: جميع الوحدات" },
  nav: {
    overview: "نظرة عامة", liquidity: "السيولة والمدفوعات", credit: "المحفظة الائتمانية", aml: "فرز تنبيهات غسل الأموال",
    supervision: "تخطيط الرقابة", studio: "استوديو السيناريوهات", approvals: "الموافقات", assistant: "المساعد",
    models: "النماذج", audit: "سجل التدقيق", schedules: "الجداول الزمنية", data: "البيانات",
  },
  data: {
    title: "البيانات", lead: "حمّل البيانات من الملفات أو مستخرجات قواعد البيانات للقراءة فقط أو واجهات REST. تُستبدل معرّفات العملاء بأسماء مستعارة، ويُفحص كل تحميل للجودة، ويُعزل التحميل الذي يفشل في فحص حرج فلا يغذي أي تشغيل.",
    loads: "التحميلات", empty: "لم تُحمَّل بيانات بعد. ارفع ملفًا أو اسحب من مصدر.", when: "الوقت", source: "المصدر", entity: "الكيان", rows: "الصفوف",
    failures: "إخفاقات حرجة", detail: "التحميل", accepted: "مقبول: نجحت جميع الفحوص الحرجة.",
    quarantined: "معزول: فشل فحص حرج. صحّح بيانات المصدر وأعد التحميل.",
    rule: "القاعدة", kind: "النوع", column: "العمود", critical: "حرج", result: "النتيجة", detail_col: "التفاصيل", lineage: "تتبع المصدر",
    file: "الملف", batch: "دفعة التحميل", transform: "التحويل", pseudonymised: "الحقول ذات الأسماء المستعارة",
    upload: "رفع ملف", formats: "CSV أو XLSX أو JSON أو ISO 20022 XML (pacs.008، pacs.009، camt.053).", control_total: "المجموع الرقابي (اختياري)",
    control_column: "العمود المطابق", upload_btn: "رفع وفحص", sources: "المصادر", pull: "اسحب الآن", query: "مستخرج SELECT",
    sql_hint: "للقراءة فقط: عبارة SELECT واحدة. يأتي الاتصال من QARAR_SOURCE_{{name}}_URL الذي يجهزه فريق المنصة.",
    records_path: "مسار السجلات", rest_hint: "GET فقط وعبر HTTPS، ويجب أن يكون المضيف على قائمة السماح.", add_source: "إضافة مصدر",
  },
  schedules: {
    title: "الجداول الزمنية", lead: "تشغيلات وتقارير متكررة. يبدأ كل تشغيل باسم مالكه، وفي أيام العمل فقط إن اخترت، ويصل كمسودة للاعتماد.",
    calendar: "تقويم أيام العمل", cal_note: "{{n}} يوم عمل هذا الشهر. التوقيت حسب {{tz}}؛ أنظمة الدفع تعمل {{hours}}.",
    when: "الموعد", next: "التشغيل القادم", last: "آخر تشغيل", pause: "إيقاف مؤقت", resume: "استئناف", run_now: "شغّل الآن", active: "فعّال", paused: "متوقف",
    new: "جدول جديد", frequency: "التكرار", time: "الوقت", weekday: "اليوم", day: "يوم الشهر", first_bd: "أول يوم عمل",
    f_daily: "يومي", f_weekly: "أسبوعي", f_monthly: "شهري", business_only: "أيام العمل فقط", send_report: "إرسال حزمة القرار بالبريد",
    recipients: "المستلمون", recipients_hint: "أسماء المستخدمين أو role:approver، مفصولة بفواصل.", create: "إنشاء الجدول",
    daily_at: "يوميًا الساعة {{at}}", weekly_at: "كل {{day}} الساعة {{at}}", monthly_day: "شهريًا في اليوم {{d}} الساعة {{at}}", monthly_first: "أول يوم عمل الساعة {{at}}",
  },
  notify: { title: "الإشعارات", empty: "لا جديد.", mark_all: "تعليم الكل كمقروء", unread: "{{n}} غير مقروءة",
    kinds: { run_completed: "اكتمل التشغيل", approval_request: "طلب موافقة", decision: "قرار", report_ready: "تقرير مجدول", threshold_breach: "تجاوز عتبة" } },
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
    pack: "حزمة القرار (DOCX)", pack_pdf: "حزمة القرار (PDF)", replay: "إعادة التشغيل والمقارنة", failed: "لم يكتمل التشغيل",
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
    monitoring: "المراقبة", validate: "اعتماد", promote: "ترقية", run_cycle: "شغّل المراقبة الآن",
    cycle_hint: "تعمل يوميًا الساعة 06:15. القراءات الكهرمانية أو الحمراء تنبّه المدققين؛ والقراءة الحمراء تعيد النموذج إلى آخر نسخة معتمدة، ويجب اعتماد النسخة المخفّضة مجددًا." },
  audit: { title: "سجل التدقيق", lead: "سجل إلحاقي فقط ومتسلسل بالتجزئة. كل حدث يخزن تجزئة الحدث السابق.",
    verify: "تحقق من السلسلة", filter: "تصفية حسب الكيان أو المستخدم", anchors: "المراسي اليومية غير القابلة للتعديل",
    anchors_hint: "كل ليلة تُوقَّع بصمة رأس السلسلة وتُكتب في تخزين للكتابة مرة واحدة. أي سلسلة يعاد كتابتها بعد ذلك لا تطابق.",
    no_anchors: "لا توجد مراسٍ بعد؛ تُكتب الأولى الساعة 23:55." },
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
