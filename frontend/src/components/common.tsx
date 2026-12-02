import ReactECharts from "echarts-for-react";
import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { Headline, Kpi, Lang } from "../api";
import { kpiValue, num, STATUS_LABEL, tr, unit } from "../format";

export function useLang(): Lang {
  const { i18n } = useTranslation();
  return (i18n.language === "ar" ? "ar" : "en") as Lang;
}

export function Decision({ headline, cite, failed }: { headline: Headline | string; cite?: ReactNode; failed?: boolean }) {
  const lang = useLang();
  const text = typeof headline === "string" ? headline : headline[lang] || headline.en;
  return (
    <div className={`decision${failed ? " failed" : ""}`}>
      <p className="sentence">{text}</p>
      {cite && <div className="cite">{cite}</div>}
    </div>
  );
}

export function Ledger({ kpis }: { kpis: Kpi[] }) {
  const lang = useLang();
  if (!kpis?.length) return null;
  return (
    <div className="ledger" role="list">
      {kpis.map((k) => (
        <div key={k.key} role="listitem">
          <div>
            <span className="v">{kpiValue(k, lang)}</span>
            {unit(k.unit, lang) && <span className="u">{unit(k.unit, lang)}</span>}
          </div>
          <div className="l">{lang === "ar" ? k.label_ar : k.label_en}</div>
        </div>
      ))}
    </div>
  );
}

export function Tag({ status }: { status: string }) {
  const lang = useLang();
  return <span className={`tag ${status}`}>{tr(STATUS_LABEL, status, lang)}</span>;
}

export type Col<T> = { key: string; label: string; num?: boolean; render?: (row: T) => ReactNode };

export function DataTable<T extends Record<string, any>>({ rows, cols, onRow, max = 200 }: {
  rows: T[]; cols: Col<T>[]; onRow?: (r: T) => void; max?: number;
}) {
  const lang = useLang();
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>{cols.map((c) => <th key={c.key} className={c.num ? "num" : ""} scope="col">{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={i} className={onRow ? "clickable" : ""} onClick={onRow ? () => onRow(r) : undefined}
                tabIndex={onRow ? 0 : undefined} onKeyDown={onRow ? (e) => e.key === "Enter" && onRow(r) : undefined}>
              {cols.map((c) => {
                const v = r[c.key];
                const shown = c.render ? c.render(r) : typeof v === "number" ? num(v, lang, 4) : typeof v === "boolean"
                  ? (v ? "✓" : "—") : Array.isArray(v) ? v.join(", ") : v ?? "—";
                return <td key={c.key} className={c.num ? "num" : ""}>{shown}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > max && <p className="muted small" style={{ marginTop: 8 }}>{rows.length - max} more rows in the export.</p>}
    </div>
  );
}

export function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function Chart({ option, tall }: { option: Record<string, any>; tall?: boolean }) {
  const lang = useLang();
  const [scheme, setScheme] = useState(0);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const f = () => setScheme((x) => x + 1);
    mq.addEventListener("change", f);
    return () => mq.removeEventListener("change", f);
  }, []);
  const ink2 = cssVar("--ink-2"), line = cssVar("--line-2"), font = cssVar("--font");
  const palette = ["--chart-1", "--chart-2", "--chart-3", "--chart-4", "--chart-5"].map(cssVar);
  const axis = { axisLabel: { color: ink2, fontFamily: font }, axisLine: { lineStyle: { color: line } }, splitLine: { lineStyle: { color: line } },
    nameTextStyle: { color: ink2, fontFamily: font } };
  const merged = {
    color: palette, textStyle: { fontFamily: font, color: ink2 }, animationDuration: 400,
    grid: { left: 56, right: 24, top: 36, bottom: 40, containLabel: true },
    tooltip: { trigger: "axis", confine: true },
    legend: { textStyle: { color: ink2, fontFamily: font }, top: 0 },
    ...option,
    xAxis: option.xAxis ? (Array.isArray(option.xAxis) ? option.xAxis : { ...axis, ...option.xAxis, inverse: lang === "ar" && option.xAxis.type !== "value" ? true : option.xAxis.inverse }) : undefined,
    yAxis: option.yAxis ? { ...axis, ...option.yAxis, position: lang === "ar" ? "right" : "left" } : undefined,
  };
  return <ReactECharts key={`${lang}-${scheme}`} option={merged} className={`chart${tall ? " tall" : ""}`} notMerge lazyUpdate />;
}

export function Loading() {
  const { t } = useTranslation();
  return <p className="muted">{t("common.loading")}</p>;
}

export function ErrorNote({ error }: { error: any }) {
  if (!error) return null;
  return <div className="notice bad" role="alert">{String(error.message || error)}</div>;
}
