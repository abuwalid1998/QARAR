export type Lang = "en" | "ar";
export type Kpi = { key: string; label_en: string; label_ar: string; value: number | string | boolean; unit: string; better?: string | null };
export type Headline = { en: string; ar: string };
export type RunSummary = {
  run_id: string; problem_id: string; module: string; mode: string; status: string; stage: string; seed: number;
  monte_carlo_paths: number; created_by: string; created_at: string; finished_at: string | null; snapshot_hash: string | null;
  solver: Record<string, any>; model_versions: Record<string, string>; timings: Record<string, number>;
  headline: Headline | null; error: Record<string, any> | null;
};
export type RunResults = RunSummary & {
  kpis: Kpi[]; results: Record<string, any>; binding_constraints: Record<string, any>[];
  invariants: { passed: boolean; errors: string[] }; parameters: Record<string, any>;
  scenario: { ref: string | null; shocks: any[] }; data_quality: any; results_sha256: string;
  recommendation_id: string | null; recommendation_status: string | null;
};
export type FormField = {
  key: string; label_en: string; label_ar: string; default: any; group: string; type: "number" | "text" | "boolean" | "select";
  min?: number; max?: number; step?: number; options?: string[]; readonly?: boolean;
};
export type Meta = { product: string; version: string; edition: string; modules: Record<string, string>;
  forms: Record<string, FormField[]>; edition_modules?: string[]; auth: { mode: "dev" | "oidc"; issuer: string | null; client_id: string }; dev_users: { username: string; display_name: string; roles: string[] }[] };
export type Scenario = { id: string; version: number; ref: string; name: string; description: string; status: string;
  shocks: any[]; owner: string; created_at: string };
export type Recommendation = { id: string; run_id: string; module: string; title: string; status: string; maker: string;
  summary: { headline: Headline; kpis: Kpi[] }; levels_required: number; levels_done: number; created_at: string;
  submitted_at: string | null; approvals: { level: number; approver: string; decision: string; comment: string; override: any; decided_at: string }[] };

import { bearer, login } from "./auth";

export class ApiError extends Error {
  constructor(public status: number, public problem: any) {
    super(problem?.detail || problem?.title || `HTTP ${status}`);
  }
}

export function currentUser(): string {
  try { return localStorage.getItem("qarar.user") || "omar.overseer"; } catch { return "omar.overseer"; }
}

export function setCurrentUser(u: string) {
  try { localStorage.setItem("qarar.user", u); } catch { /* storage unavailable */ }
}

function key() {
  return `ui_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

export async function api<T = any>(path: string, init: RequestInit & { json?: any } = {}): Promise<T> {
  const token = await bearer(currentUser());
  const headers: Record<string, string> = { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init.headers as any) };
  let body = init.body;
  if (init.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.json);
  }
  if ((init.method || "GET") !== "GET") headers["Idempotency-Key"] = key();
  const r = await fetch(`/api/v1${path}`, { ...init, headers, body });
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (r.status === 401 && path !== "/meta") { login(); throw new ApiError(r.status, data); }
  if (r.status === 403 && data?.type?.endsWith("/mfa-required")) { login(true); throw new ApiError(r.status, data); }
  if (!r.ok) throw new ApiError(r.status, data);
  return data as T;
}

export async function download(path: string, filename: string) {
  const r = await fetch(`/api/v1${path}`, { headers: { Authorization: `Bearer ${await bearer(currentUser())}` } });
  if (!r.ok) throw new ApiError(r.status, await r.json().catch(() => ({})));
  const blob = await r.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

export async function waitForRun(runId: string, onStage: (stage: string) => void): Promise<RunSummary> {
  // Server-Sent Events carry the stage changes; polling is the fallback.
  return new Promise((resolve) => {
    let done = false;
    const poll = async () => {
      while (!done) {
        const s = await api<RunSummary>(`/runs/${runId}`);
        if (!["queued", "running"].includes(s.status)) { done = true; resolve(s); return; }
        onStage(s.stage === "compute" ? "snapshot" : s.status);
        await new Promise((r) => setTimeout(r, 600));
      }
    };
    poll();
  });
}
