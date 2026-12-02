import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { api, type FormField, type RunResults, type RunSummary, type Scenario, waitForRun } from "../api";
import { MODULE_LABEL, tr } from "../format";
import { Decision, ErrorNote, useLang } from "./common";
import { RunView } from "./RunView";

const STAGES = ["queued", "running", "snapshot", "computed", "done"] as const;

export function ModuleRunner({ module, fields, scenarioFilter }: {
  module: string; fields: FormField[]; scenarioFilter?: (s: Scenario) => boolean;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const [params, setParams] = useState<Record<string, any>>(() => Object.fromEntries(fields.map((f) => [f.key, f.default])));
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [scenarioRef, setScenarioRef] = useState<string>("");
  const [mode, setMode] = useState("interactive");
  const [paths, setPaths] = useState(10000);
  const [stage, setStage] = useState<string | null>(null);
  const [run, setRun] = useState<RunResults | null>(null);
  const [failed, setFailed] = useState<RunSummary | null>(null);
  const [err, setErr] = useState<any>(null);
  const [search, setSearch] = useSearchParams();

  useEffect(() => {
    setParams(Object.fromEntries(fields.map((f) => [f.key, f.default])));
    setRun(null); setFailed(null); setStage(null);
  }, [module, fields]);

  useEffect(() => {
    api<Scenario[]>("/scenarios").then((s) => {
      const list = scenarioFilter ? s.filter(scenarioFilter) : s;
      setScenarios(list);
      const outage = list.find((x) => x.shocks.some((sh) => sh.type === "provider_outage") && x.status === "approved");
      if (module === "M1.outage_reroute" && outage && !search.get("run")) setScenarioRef((cur) => cur || outage.ref);
    }).catch(setErr);
  }, [module]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadRun = useCallback(async (id: string) => {
    const s = await api<RunSummary>(`/runs/${id}`);
    if (s.status === "succeeded") {
      const res = await api<RunResults>(`/runs/${id}/results`);
      setRun(res); setFailed(null);
      setScenarioRef(res.scenario?.ref || "");
      setParams((cur) => ({ ...cur, ...Object.fromEntries(Object.entries(res.parameters || {}).filter(([k]) => k in cur)) }));
    }
    else if (["queued", "running"].includes(s.status)) { setStage(s.status); }
    else { setFailed(s); try { setRun(await api<RunResults>(`/runs/${id}/results`)); } catch { setRun(null); } }
  }, []);

  useEffect(() => {
    const id = search.get("run");
    if (id) loadRun(id).catch(setErr);
  }, [search, loadRun]);

  const start = async () => {
    setErr(null); setRun(null); setFailed(null); setStage("queued");
    try {
      const s = await api<RunSummary>("/runs", { method: "POST", json: {
        problem: { module, scenario_ref: scenarioRef || null, parameters: params }, mode, monte_carlo_paths: paths, seed: 20261202 } });
      const final = await waitForRun(s.run_id, setStage);
      setStage("done");
      setSearch({ run: final.run_id }, { replace: true });
    } catch (e) { setErr(e); setStage(null); }
  };

  const idx = stage ? STAGES.indexOf(stage as any) : -1;
  return (
    <div>
      <div className="sheet" style={{ marginBottom: 22 }}>
        <div className="row" style={{ alignItems: "flex-end", marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>{t("run.parameters")}</h2>
          <span className="spacer" />
          <span className="muted small">{tr(MODULE_LABEL, module, lang)}</span>
        </div>
        <div className="fields">
          {fields.map((f) => (
            <label className="field" key={f.key}>
              {lang === "ar" ? f.label_ar : f.label_en}
              {f.type === "boolean" ? (
                <input type="checkbox" checked={!!params[f.key]} onChange={(e) => setParams({ ...params, [f.key]: e.target.checked })} />
              ) : f.type === "select" ? (
                <select value={params[f.key]} onChange={(e) => setParams({ ...params, [f.key]: e.target.value })}>
                  {f.options!.map((o) => <option key={o}>{o}</option>)}
                </select>
              ) : (
                <input type={f.type === "number" ? "number" : "text"} value={params[f.key]} readOnly={f.readonly}
                  min={f.min} max={f.max} step={f.step ?? "any"}
                  onChange={(e) => setParams({ ...params, [f.key]: f.type === "number" ? Number(e.target.value) : e.target.value })} />
              )}
            </label>
          ))}
          <label className="field">{t("run.scenario")}
            <select value={scenarioRef} onChange={(e) => setScenarioRef(e.target.value)}>
              <option value="">{t("run.no_scenario")}</option>
              {scenarios.map((s) => <option key={s.ref} value={s.ref}>{s.name} (v{s.version})</option>)}
            </select>
          </label>
          <label className="field">{t("run.mode")}
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="interactive">{t("run.interactive")}</option>
              <option value="batch">{t("run.batch")}</option>
            </select>
          </label>
          <label className="field">{t("run.paths")}
            <input type="number" value={paths} min={100} max={200000} step={100} onChange={(e) => setPaths(Number(e.target.value))} />
          </label>
        </div>
        <div className="row" style={{ marginTop: 16 }}>
          <button className="btn" onClick={start} disabled={!!stage && stage !== "done"}>
            {stage && stage !== "done" ? t("run.running") : t("run.run")}
          </button>
          {stage && (
            <ol className="stages" aria-live="polite">
              {STAGES.map((s, i) => (
                <li key={s} className={i < idx || stage === "done" ? "done" : i === idx ? "now" : ""}>{t(`run.stages.${s}`)}</li>
              ))}
            </ol>
          )}
        </div>
        <ErrorNote error={err} />
      </div>
      {failed && !run && (
        <Decision failed headline={failed.status === "blocked" ? t("run.blocked") : `${t("run.failed")}: ${failed.error?.title ?? failed.status}`} />
      )}
      {failed && run && <Decision failed headline={run.headline || failed.status} />}
      {run && !failed && <RunView run={run} onChange={() => loadRun(run.run_id)} />}
    </div>
  );
}
