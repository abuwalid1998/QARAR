import type { RunResults } from "../api";
import { num } from "../format";
import { Chart, cssVar, DataTable, useLang } from "./common";

const L = (lang: string, en: string, ar: string) => (lang === "ar" ? ar : en);

const clock = (i: number, minutes = 60) => {
  const m = i * minutes;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
};

function histBars(h: { edges: number[]; counts: number[] }, mark?: number, markLabel?: string) {
  const mids = h.counts.map((_, i) => (h.edges[i] + h.edges[i + 1]) / 2);
  const span = Math.max(...mids) - Math.min(...mids);
  const fmt = (m: number) => (span >= 1000 ? `${Math.round(m / 1000)}k` : span >= 10 ? Math.round(m).toString() : m.toFixed(2));
  return {
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: mids.map(fmt) },
    yAxis: { type: "value" },
    series: [{
      type: "bar", data: h.counts, barCategoryGap: "8%",
      markLine: mark !== undefined ? {
        symbol: "none", label: { formatter: markLabel }, lineStyle: { color: cssVar("--chart-2"), width: 2, type: "solid" },
        data: [{ xAxis: mids.reduce((b, m, i) => (Math.abs(m - mark) < Math.abs(mids[b] - mark) ? i : b), 0) }],
      } : undefined,
    }],
  };
}

export function ModuleCharts({ run }: { run: RunResults }) {
  const lang = useLang();
  const r = run.results || {};
  switch (run.module) {
    case "M1.buffer": {
      const fan = r.ncp_fan;
      const T = fan["50"].length;
      return (
        <div className="grid-even">
          <div className="sheet">
            <h2>{L(lang, "Peak liquidity need across paths", "ذروة الحاجة للسيولة عبر المسارات")}</h2>
            <Chart option={histBars(r.buffer.histogram, r.buffer.buffer, L(lang, "buffer", "الاحتياطي"))} />
          </div>
          <div className="sheet">
            <h2>{L(lang, "Net cumulative position (P1–P99)", "صافي المركز التراكمي (P1–P99)")}</h2>
            <Chart option={{
              xAxis: { type: "category", data: Array.from({ length: T }, (_, i) => clock(i, r.bucket_minutes || 60)) }, yAxis: { type: "value" },
              series: [
                { name: "P1", type: "line", data: fan["1"], showSymbol: false, lineStyle: { type: "dashed" } },
                { name: "P50", type: "line", data: fan["50"], showSymbol: false, lineStyle: { width: 3 } },
                { name: "P99", type: "line", data: fan["99"], showSymbol: false, lineStyle: { type: "dashed" } },
              ],
            }} />
          </div>
          {r.daily_buffers?.length > 1 && (
            <div className="sheet" style={{ gridColumn: "1 / -1" }}>
              <h2>{L(lang, "Minimum buffer for the next business days", "الحد الأدنى للاحتياطي لأيام العمل القادمة")}</h2>
              <Chart option={{
                xAxis: { type: "category", data: r.daily_buffers.map((d: any) => d.date) }, yAxis: { type: "value", name: "USD m" },
                series: [{ name: L(lang, "Buffer", "الاحتياطي"), type: "bar", data: r.daily_buffers.map((d: any) => d.buffer) },
                  { name: "P99", type: "line", data: r.daily_buffers.map((d: any) => d.p99_need) }],
              }} />
            </div>
          )}
          <div className="sheet" style={{ gridColumn: "1 / -1" }}>
            <h2>{L(lang, "BCBS 248 intraday monitoring indicators", "مؤشرات مراقبة السيولة خلال اليوم (BCBS 248)")}</h2>
            <DataTable rows={Object.entries(r.bcbs248).map(([k, v]) => ({ indicator: k.replace(/_/g, " "), value: typeof v === "object" ? JSON.stringify(v) : v }))}
              cols={[{ key: "indicator", label: L(lang, "Indicator", "المؤشر") }, { key: "value", label: L(lang, "Value", "القيمة") }]} />
          </div>
        </div>
      );
    }
    case "M1.system_heatmap": {
      const ps = r.participants;
      const T = ps[0].heat.length;
      return (
        <div className="stack">
          <div className="sheet">
            <h2>{L(lang, `Liquidity usage (P${r.quantile}) as a share of available liquidity, by participant and hour`,
              `استخدام السيولة (P${r.quantile}) كنسبة من السيولة المتاحة، لكل مشارك وساعة`)}</h2>
            <Chart tall option={{
              tooltip: { trigger: "item", formatter: (x: any) => `${ps[x.data[1]].institution_id}, ${clock(x.data[0])}: ${Math.round(100 * x.data[2])}%` },
              grid: { left: 70, right: 24, top: 10, bottom: 60, containLabel: true },
              xAxis: { type: "category", data: Array.from({ length: T }, (_, i) => clock(i)) },
              yAxis: { type: "category", data: ps.map((x: any) => x.institution_id), inverse: true, axisLabel: { fontSize: 9, interval: 0 } },
              visualMap: { min: 0, max: 1.2, orient: "horizontal", left: "center", bottom: 0, precision: 2,
                inRange: { color: ["#e3eeec", "#6b8f9c", "#d9a21b", "#b0392c"] } },
              series: [{ type: "heatmap", data: ps.flatMap((x: any, i: number) => x.heat.map((h: number, t: number) => [t, i, h])) }],
            }} />
            <p className="muted small">{L(lang, "Red cells: usage at or above the participant's available intraday liquidity (balance plus intraday credit).",
              "الخلايا الحمراء: استخدام يساوي أو يتجاوز السيولة المتاحة خلال اليوم (الرصيد والائتمان خلال اليوم).")}</p>
          </div>
          <div className="grid-2">
            <div className="sheet">
              <h2>{L(lang, "Watch-list", "قائمة المراقبة")}</h2>
              <DataTable rows={ps} max={30} cols={[
                { key: "institution_id", label: L(lang, "Participant", "المشارك") },
                { key: "available", label: L(lang, "Available (USD m)", "المتاح (مليون دولار)"), num: true },
                { key: "peak_usage_q", label: L(lang, "Peak usage", "ذروة الاستخدام"), num: true },
                { key: "peak_bucket", label: L(lang, "At", "عند"), render: (x: any) => clock(x.peak_bucket) },
                { key: "breach_probability", label: L(lang, "P(breach)", "احتمال التجاوز"), num: true },
                { key: "at_risk", label: L(lang, "At risk", "معرض للخطر") },
              ]} />
            </div>
            <div className="sheet">
              <h2>{L(lang, "System usage through the day", "استخدام النظام خلال اليوم")}</h2>
              <Chart option={{ xAxis: { type: "category", data: r.system_usage_q.map((_: any, i: number) => clock(i)) }, yAxis: { type: "value", name: "USD m" },
                series: [{ type: "line", areaStyle: { opacity: 0.25 }, showSymbol: false, data: r.system_usage_q }] }} />
            </div>
          </div>
        </div>
      );
    }
    case "M1.intraday_credit": {
      const ps = r.participants.filter((x: any) => x.gap > 0 || x.credit_line > 0);
      const classes = Object.keys(r.collateral_by_class);
      const CL: Record<string, { en: string; ar: string }> = {
        cb_bills: { en: "Central-bank bills", ar: "أذونات البنك المركزي" }, govt_bonds: { en: "Government bonds", ar: "سندات حكومية" },
        covered_bonds: { en: "Covered bonds", ar: "سندات مغطاة" }, corporate_bonds: { en: "Corporate bonds", ar: "سندات شركات" } };
      return (
        <div className="stack">
          <div className="grid-2">
            <div className="sheet">
              <h2>{L(lang, "Need above own liquidity, and the credit line recommended", "الحاجة فوق السيولة الذاتية والخط الائتماني الموصى به")}</h2>
              <Chart option={{
                xAxis: { type: "category", data: ps.map((x: any) => x.institution_id) }, yAxis: { type: "value", name: "USD m" },
                series: [
                  { name: L(lang, "Gap", "الفجوة"), type: "bar", data: ps.map((x: any) => x.gap) },
                  { name: L(lang, "Credit line", "الخط الائتماني"), type: "bar", data: ps.map((x: any) => x.credit_line) },
                  { name: L(lang, "Uncovered", "غير مغطى"), type: "bar", data: ps.map((x: any) => x.uncovered), itemStyle: { color: cssVar("--chart-4") } },
                ],
              }} />
            </div>
            <div className="sheet">
              <h2>{L(lang, "Collateral pledged", "الضمانات المرهونة")}</h2>
              <Chart option={{
                tooltip: { trigger: "item" },
                series: [{ type: "pie", radius: ["45%", "70%"], label: { formatter: "{b}\n{d}%" },
                  data: classes.filter((k) => r.collateral_by_class[k] > 0).map((k) => ({ name: CL[k]?.[lang] ?? k, value: r.collateral_by_class[k] })) }],
              }} />
            </div>
          </div>
          <div className="sheet">
            <h2>{L(lang, "Recommendation by participant", "التوصية لكل مشارك")}</h2>
            <DataTable rows={ps} cols={[
              { key: "institution_id", label: L(lang, "Participant", "المشارك") },
              { key: "need", label: L(lang, `Need (P${r.quantile})`, `الحاجة (P${r.quantile})`), num: true },
              { key: "available", label: L(lang, "Own liquidity", "السيولة الذاتية"), num: true },
              { key: "credit_line", label: L(lang, "Credit line", "الخط الائتماني"), num: true },
              { key: "collateral", label: L(lang, "Collateral", "الضمانات"), render: (x: any) => Object.entries(x.collateral).map(([k, v]: any) => `${CL[k]?.[lang] ?? k}: ${num(v, lang)}`).join("، ") },
              { key: "breach_before", label: L(lang, "P(breach) before", "احتمال التجاوز قبل"), num: true },
              { key: "breach_after", label: L(lang, "after", "بعد"), num: true },
            ]} />
          </div>
        </div>
      );
    }
    case "M1.schedule": {
      const T = r.cumulative_usage.length;
      return (
        <div className="stack">
          <div className="sheet">
            <h2>{L(lang, "Cumulative liquidity usage: optimized vs first-in-first-out", "الاستخدام التراكمي للسيولة: الجدول الأمثل مقابل الأسبقية")}</h2>
            <Chart option={{
              xAxis: { type: "category", data: Array.from({ length: T }, (_, i) => `${i}:00`) }, yAxis: { type: "value", name: "USD m" },
              series: [
                { name: L(lang, "Optimized", "الأمثل"), type: "line", step: "end", data: r.cumulative_usage, showSymbol: false, lineStyle: { width: 3 } },
                { name: "FIFO", type: "line", step: "end", data: r.fifo_cumulative_usage, showSymbol: false, lineStyle: { type: "dashed" } },
              ],
            }} />
          </div>
          <div className="sheet">
            <h2>{L(lang, "Release schedule", "جدول الإطلاق")}</h2>
            <DataTable rows={r.schedule} cols={[
              { key: "payment_id", label: "ID" }, { key: "priority", label: L(lang, "Priority", "الأولوية") },
              { key: "value", label: "USD m", num: true }, { key: "earliest", label: L(lang, "Earliest", "الأبكر"), num: true },
              { key: "deadline", label: L(lang, "Deadline", "الموعد النهائي"), num: true },
              { key: "release_bucket", label: L(lang, "Release", "الإطلاق"), num: true },
            ]} />
          </div>
        </div>
      );
    }
    case "M1.outage_reroute": {
      const chans = Object.keys(r.channel_load);
      const T = r.channel_load[chans[0]].length;
      return (
        <div className="stack">
          <div className="sheet">
            <h2>{L(lang, "Channel utilisation after rerouting (load ÷ capacity, by hour)", "استخدام القنوات بعد إعادة التوجيه (الحمل ÷ السعة لكل ساعة)")}</h2>
            <Chart option={{
              tooltip: { trigger: "item", formatter: (p: any) => `${chans[p.data[1]]}, h${p.data[0]}: ${p.data[2] < 0 ? L(lang, "outage", "انقطاع") : `${Math.round(100 * p.data[2])}%`}` },
              grid: { left: 70, right: 24, top: 10, bottom: 60, containLabel: true },
              xAxis: { type: "category", data: Array.from({ length: T }, (_, i) => `h${i}`) },
              yAxis: { type: "category", data: chans },
              visualMap: { min: 0, max: 1, orient: "horizontal", left: "center", bottom: 0, precision: 2,
                inRange: { color: ["#e3eeec", "#6b8f9c", "#d9a21b", "#b0392c"] }, outOfRange: { color: "#15232d" } },
              series: [{ type: "heatmap", data: chans.flatMap((c, ci) => r.channel_load[c].map((l: number, t: number) => {
                const cap = r.channel_capacity[c][t];
                return [t, ci, cap > 0 ? Math.min(1, l / cap) : -1];
              })) }],
            }} />
            <p className="muted small">{L(lang, "Dark cells: channel down. Red: at capacity, which is where an extra unit of capacity has value.",
              "الخلايا الداكنة: القناة متوقفة. الأحمر: عند السعة القصوى، حيث تكون لوحدة سعة إضافية قيمة.")}</p>
          </div>
          <div className="grid-2">
            <div className="sheet">
              <h2>{L(lang, "Reroute plan", "خطة إعادة التوجيه")}</h2>
              <DataTable rows={r.plan} cols={[
                { key: "channel_id", label: L(lang, "Channel", "القناة") },
                { key: "volume", label: L(lang, "Volume", "الحجم"), num: true },
                { key: "outage_hours", label: L(lang, "Outage h", "ساعات الانقطاع"), num: true },
                { key: "extra_capacity", label: L(lang, "Extra capacity", "سعة إضافية"), num: true },
                { key: "mv", label: L(lang, "Value of +1 capacity", "قيمة +1 سعة"), num: true, render: (x: any) => num(x.marginal_value_of_capacity.sum, lang) },
              ]} />
            </div>
            <div className="sheet">
              <h2>{L(lang, "Unroutable volume, 10,000-path stress", "الحجم غير القابل للتوجيه عبر مسارات الضغط")}</h2>
              <Chart option={histBars(r.monte_carlo.histogram)} />
              <p className="muted small">P50 {num(r.monte_carlo.unrouted_volume.P50, lang)}; P95 {num(r.monte_carlo.unrouted_volume.P95, lang)}; P99 {num(r.monte_carlo.unrouted_volume.P99, lang)}</p>
            </div>
          </div>
          <div className="grid-even">
            <div className="sheet">
              <h2>{L(lang, "Affected institutions (value disrupted)", "المؤسسات المتأثرة (القيمة المتأثرة)")}</h2>
              <DataTable rows={r.disrupted.affected_institutions} cols={[
                { key: "institution_id", label: L(lang, "Institution", "المؤسسة") }, { key: "value_musd", label: "USD m", num: true }]} />
            </div>
            <div className="sheet">
              <h2>{L(lang, "Queue replay (discrete-event)", "إعادة محاكاة الطوابير (أحداث متقطعة)")}</h2>
              <DataTable rows={Object.entries(r.des_replay.channels).map(([c, v]: any) => ({ channel: c, ...v }))} cols={[
                { key: "channel", label: L(lang, "Channel", "القناة") }, { key: "queue_peak", label: L(lang, "Queue peak", "ذروة الطابور"), num: true },
                { key: "avg_wait_minutes", label: L(lang, "Avg wait (min)", "متوسط الانتظار (دقيقة)"), num: true },
                { key: "backlog_end", label: L(lang, "Backlog at end", "المتأخرات"), num: true }]} />
            </div>
          </div>
        </div>
      );
    }
    case "M2.allocation": {
      const fr = r.efficient_frontier || [];
      const sectors = Object.entries(r.summary.by_sector).sort((a: any, b: any) => b[1] - a[1]).slice(0, 12);
      return (
        <div className="stack">
          <div className="grid-even">
            <div className="sheet">
              <h2>{L(lang, "Efficient frontier: return vs expected loss", "الحد الكفء: العائد مقابل الخسارة المتوقعة")}</h2>
              <Chart option={{
                tooltip: { trigger: "item" },
                xAxis: { type: "value", name: "EL", scale: true }, yAxis: { type: "value", name: L(lang, "Return", "العائد"), scale: true },
                series: [
                  { type: "line", data: fr.filter((p: any) => !p.current).map((p: any) => [p.expected_loss, p.expected_risk_adjusted_return]), symbolSize: 7 },
                  { type: "scatter", data: fr.filter((p: any) => p.current).map((p: any) => [p.expected_loss, p.expected_risk_adjusted_return]),
                    symbolSize: 18, itemStyle: { color: cssVar("--chart-2") } },
                ],
              }} />
            </div>
            <div className="sheet">
              <h2>{L(lang, "Funded amount by sector (top 12)", "المبلغ الممول حسب القطاع (أعلى 12)")}</h2>
              <Chart option={{
                tooltip: { trigger: "axis" }, xAxis: { type: "value" },
                yAxis: { type: "category", data: sectors.map((s) => s[0]), inverse: true },
                series: [{ type: "bar", data: sectors.map((s) => s[1]) }],
              }} />
            </div>
          </div>
          <div className="sheet">
            <h2>{L(lang, "Funded applications", "الطلبات الممولة")}</h2>
            <DataTable rows={r.allocation} cols={[
              { key: "application_id", label: "ID" }, { key: "product", label: L(lang, "Product", "المنتج") },
              { key: "sector", label: L(lang, "Sector", "القطاع") }, { key: "amount", label: "USD m", num: true },
              { key: "pd", label: "PD", num: true }, { key: "lgd", label: "LGD", num: true },
              { key: "margin", label: L(lang, "Risk-adj. margin", "الهامش المعدل"), num: true },
              { key: "reason", label: L(lang, "Main risk drivers", "أهم محركات المخاطر"),
                render: (x: any) => (x.reason_codes || []).map((c: any) => (lang === "ar" ? c.ar : c.en)).join("، ") },
            ]} max={60} />
          </div>
        </div>
      );
    }
    case "M3.triage": {
      const load = r.analyst_load;
      return (
        <div className="stack">
          <div className="sheet">
            <h2>{L(lang, "Analyst hours assigned vs capacity", "ساعات المحللين المخصصة مقابل السعة")}</h2>
            <Chart option={{
              xAxis: { type: "category", data: load.map((a: any) => a.analyst_id) }, yAxis: { type: "value", name: "h" },
              series: [
                { name: L(lang, "Assigned", "مخصص"), type: "bar", data: load.map((a: any) => a.assigned_hours) },
                { name: L(lang, "Capacity", "السعة"), type: "line", step: "middle", data: load.map((a: any) => a.capacity_hours), showSymbol: false },
              ],
            }} />
          </div>
          {r.cases?.length > 0 && (
            <div className="sheet">
              <h2>{L(lang, `Linked cases: ${r.linked_alerts} alerts grouped into ${r.linked_cases} cases`,
                `الحالات المترابطة: ${r.linked_alerts} تنبيهًا في ${r.linked_cases} حالة`)}</h2>
              <DataTable rows={[...r.cases].sort((a: any, b: any) => b.expected_value - a.expected_value)} max={25} cols={[
                { key: "case_id", label: L(lang, "Case", "الحالة") },
                { key: "n", label: L(lang, "Alerts", "التنبيهات"), num: true, render: (x: any) => x.alerts.length },
                { key: "customers", label: L(lang, "Linked customers", "العملاء المترابطون"), render: (x: any) => x.customers.join(", ") },
                { key: "effort_hours", label: L(lang, "Effort (h)", "الجهد (ساعة)"), num: true },
                { key: "expected_value", label: L(lang, "Exp. value", "القيمة المتوقعة"), num: true },
                { key: "analyst_id", label: L(lang, "Analyst", "المحلل"), render: (x: any) => x.analyst_id ?? L(lang, "not this period", "ليس في هذه الفترة") },
              ]} />
            </div>
          )}
          <div className="sheet">
            <h2>{L(lang, "Work queue (mandatory first, then by expected value)", "قائمة العمل (الإلزامية أولًا ثم حسب القيمة المتوقعة)")}</h2>
            <DataTable rows={r.assignments.filter((a: any) => a.selected)} cols={[
              { key: "alert_id", label: "ID" }, { key: "scenario_code", label: L(lang, "Scenario", "السيناريو") },
              { key: "mandatory", label: L(lang, "Mandatory", "إلزامي") }, { key: "analyst_id", label: L(lang, "Analyst", "المحلل") },
              { key: "p_suspicious", label: "p", num: true }, { key: "expected_value", label: L(lang, "Exp. value", "القيمة المتوقعة"), num: true },
              { key: "sla_hours_left", label: L(lang, "SLA h left", "ساعات متبقية"), num: true },
              { key: "why", label: L(lang, "Top features (SHAP)", "أهم الخصائص (SHAP)"), render: (x: any) => (x.reason_codes || []).map((c: any) => c.feature).join(", ") },
            ]} max={80} />
          </div>
        </div>
      );
    }
    case "M3.quality_backtest": {
      const ok = r.periods.filter((p: any) => p.status === "ok");
      const xs = ok.map((p: any) => `P${p.period}`);
      const line = (who: string, k: string, name: string, dashed = false) => ({ name, type: "line", data: ok.map((p: any) => +(100 * p[who][k]).toFixed(1)),
        lineStyle: dashed ? { type: "dashed" } : { width: 3 }, symbolSize: 6 });
      return (
        <div className="stack">
          <div className="grid-even">
            <div className="sheet">
              <h2>{L(lang, "Confirmed suspicious alerts worked within SLA (%)", "التنبيهات المشبوهة المؤكدة المعالجة ضمن المهلة (%)")}</h2>
              <Chart option={{ xAxis: { type: "category", data: xs }, yAxis: { type: "value", max: 100 },
                series: [line("optimizer", "confirmed_coverage", L(lang, "Optimizer", "المحسِّن")), line("fifo", "confirmed_coverage", L(lang, "FIFO", "الأسبقية"), true)] }} />
            </div>
            <div className="sheet">
              <h2>{L(lang, "Hit rate of investigated alerts (%)", "معدل الإصابة في التنبيهات المعالجة (%)")}</h2>
              <Chart option={{ xAxis: { type: "category", data: xs }, yAxis: { type: "value" },
                series: [line("optimizer", "hit_rate", L(lang, "Optimizer", "المحسِّن")), line("fifo", "hit_rate", L(lang, "FIFO", "الأسبقية"), true)] }} />
            </div>
          </div>
          <div className="sheet">
            <h2>{L(lang, "Per period", "لكل فترة")}</h2>
            <DataTable rows={ok.map((p: any) => ({ period: p.period, confirmed_total: p.confirmed_total,
              o_cov: 100 * p.optimizer.confirmed_coverage, f_cov: 100 * p.fifo.confirmed_coverage, o_sla: p.optimizer.sla_breaches,
              f_sla: p.fifo.sla_breaches, o_m: 100 * p.optimizer.mandatory_coverage, f_m: 100 * p.fifo.mandatory_coverage }))} cols={[
              { key: "period", label: L(lang, "Period", "الفترة") },
              { key: "confirmed_total", label: L(lang, "Confirmed", "المؤكدة"), num: true },
              { key: "o_cov", label: L(lang, "Coverage % (opt.)", "التغطية % (المحسِّن)"), num: true },
              { key: "f_cov", label: L(lang, "Coverage % (FIFO)", "التغطية % (الأسبقية)"), num: true },
              { key: "o_sla", label: L(lang, "SLA breaches (opt.)", "تجاوزات (المحسِّن)"), num: true },
              { key: "f_sla", label: L(lang, "SLA breaches (FIFO)", "تجاوزات (الأسبقية)"), num: true },
              { key: "o_m", label: L(lang, "Mandatory % (opt.)", "الإلزامية % (المحسِّن)"), num: true },
              { key: "f_m", label: L(lang, "Mandatory % (FIFO)", "الإلزامية % (الأسبقية)"), num: true },
            ]} />
            <p className="muted small" style={{ marginTop: 8 }}>{L(lang,
              "Synthetic periods with outcomes drawn from the same latent risk as the features. On client data, periods are rolling windows of closed alerts.",
              "فترات اصطناعية بنتائج مأخوذة من نفس المخاطر الكامنة للخصائص. على بيانات العميل، تكون الفترات نوافذ متحركة من التنبيهات المغلقة.")}</p>
          </div>
        </div>
      );
    }
    case "M4.schedule": {
      const cal = r.calendar.filter((c: any) => c.month !== null);
      const months = Array.from({ length: 12 }, (_, i) => i + 1);
      const insts = cal.map((c: any) => c.institution_id);
      return (
        <div className="stack">
          <div className="sheet">
            <h2>{L(lang, "Inspection calendar, colored by risk score", "خطة التفتيش ملونة حسب درجة المخاطر")}</h2>
            <Chart tall option={{
              tooltip: { trigger: "item" },
              grid: { left: 70, right: 24, top: 20, bottom: 60, containLabel: true },
              xAxis: { type: "category", data: months.map((m) => `M${m}`) },
              yAxis: { type: "category", data: insts, axisLabel: { fontSize: 10 } },
              visualMap: { min: 0, max: 100, orient: "horizontal", left: "center", bottom: 0, calculable: false,
                inRange: { color: ["#cfe3e0", "#d9a21b", "#b0392c"] } },
              series: [{ type: "heatmap", data: cal.flatMap((c: any) => Array.from({ length: c.duration_months || 1 },
                (_, k) => [c.month + k, insts.indexOf(c.institution_id), c.risk_score])) }],
            }} />
          </div>
          <div className="sheet">
            <h2>{L(lang, "Plan", "الخطة")}</h2>
            <DataTable rows={cal} cols={[
              { key: "institution_id", label: L(lang, "Institution", "المؤسسة") }, { key: "type", label: L(lang, "Type", "النوع") },
              { key: "risk_score", label: L(lang, "Risk", "المخاطر"), num: true }, { key: "month", label: L(lang, "Months", "الأشهر"), render: (x: any) => x.duration_months > 1 ? `${x.month + 1}–${x.month + x.duration_months}` : x.month + 1 },
              { key: "team_id", label: L(lang, "Team", "الفريق") }, { key: "mandatory", label: L(lang, "Mandatory", "إلزامي") },
              { key: "scope", label: L(lang, "Scope", "النطاق"), render: (x: any) => `${x.scope.type}: ${x.scope.areas.join(", ")}` },
              { key: "exam_days", label: L(lang, "Examiner days", "أيام المفتشين"), num: true },
            ]} />
          </div>
        </div>
      );
    }
    case "STUDIO.credit_stress":
      return (
        <div className="grid-2">
          <div className="sheet">
            <h2>{L(lang, "System credit-loss distribution", "توزيع خسائر الائتمان للنظام")}</h2>
            <Chart option={histBars(r.histogram, r.system.P99, "P99")} />
          </div>
          <div className="sheet">
            <h2>{L(lang, "Most exposed banks", "البنوك الأكثر تعرضًا")}</h2>
            <DataTable rows={r.per_bank} max={10} cols={[
              { key: "institution_id", label: L(lang, "Bank", "البنك") }, { key: "P99", label: "P99", num: true },
              { key: "capital", label: L(lang, "Capital", "رأس المال"), num: true },
              { key: "p_capital_depletion", label: L(lang, "P(depletion)", "احتمال الاستنزاف"), num: true }]} />
          </div>
        </div>
      );
    case "STUDIO.deposit_run":
      return (
        <div className="sheet">
          <h2>{L(lang, "P99 liquidity gap by bank (outflow minus HQLA)", "فجوة السيولة P99 لكل بنك")}</h2>
          <Chart option={{
            xAxis: { type: "category", data: r.per_bank.map((b: any) => b.institution_id) }, yAxis: { type: "value", name: "USD m" },
            series: [{ type: "bar", data: r.per_bank.map((b: any) => ({ value: b.liquidity_gap_P99,
              itemStyle: { color: b.liquidity_gap_P99 > 0 ? cssVar("--chart-4") : cssVar("--chart-1") } })) }],
          }} />
        </div>
      );
    case "STUDIO.contagion": {
      const hit = new Map(r.affected.map((a: any) => [a.institution_id, a]));
      return (
        <div className="grid-2">
          <div className="sheet">
            <h2>{L(lang, "Interbank exposure network", "شبكة التعرضات بين البنوك")}</h2>
            <Chart tall option={{
              tooltip: { trigger: "item" },
              series: [{
                type: "graph", layout: "force", roam: true, force: { repulsion: 140, edgeLength: 70 },
                label: { show: true, fontSize: 10 }, edgeSymbol: ["none", "arrow"], edgeSymbolSize: 6,
                data: r.network.nodes.map((n: string) => {
                  const a: any = hit.get(n);
                  return { name: n, symbolSize: 12 + 26 * (a?.debtrank_distress ?? 0),
                    itemStyle: { color: a?.initially_failed ? "#b0392c" : a ? "#d9a21b" : "#6b8f9c" } };
                }),
                links: r.network.edges.map((e: any) => ({ source: e.from, target: e.to, value: e.amount })),
                lineStyle: { opacity: 0.35, curveness: 0.15 },
              }],
            }} />
          </div>
          <div className="sheet">
            <h2>{L(lang, "Affected institutions in order", "المؤسسات المتأثرة بالترتيب")}</h2>
            <DataTable rows={r.affected} cols={[
              { key: "institution_id", label: L(lang, "Bank", "البنك") },
              { key: "debtrank_distress", label: "DebtRank", num: true }, { key: "en_default", label: L(lang, "Defaults", "تعثر") }]} />
          </div>
        </div>
      );
    }
    case "STUDIO.reverse_stress":
      return (
        <div className="sheet">
          <h2>{L(lang, "Bisection search for the smallest breaking shock", "البحث بالتنصيف عن أصغر صدمة حرجة")}</h2>
          <Chart option={{
            xAxis: { type: "category", data: (r.trace || []).map((_: any, i: number) => i + 1) }, yAxis: { type: "value", name: "σ" },
            series: [{ type: "line", data: (r.trace || []).map((x: any) => x.shock) }],
          }} />
        </div>
      );
    default:
      return null;
  }
}
