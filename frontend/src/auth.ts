// OIDC Authorization Code flow with PKCE (RFC 7636) against Keycloak, without a client library.
// Tokens live in sessionStorage only (cleared when the tab closes); the refresh token renews them.

export type AuthConfig = { mode: "dev" | "oidc"; issuer: string | null; client_id: string };

let config: AuthConfig = { mode: "dev", issuer: null, client_id: "qarar-web" };
const KEY = "qarar.oidc";

type Stored = { access_token: string; refresh_token?: string; id_token?: string; expires_at: number };

export function configureAuth(c: AuthConfig) { config = c; }
export function authMode() { return config.mode; }

function store(): Stored | null {
  try { return JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch { return null; }
}
function save(t: any) {
  const s: Stored = { access_token: t.access_token, refresh_token: t.refresh_token, id_token: t.id_token,
    expires_at: Date.now() + (t.expires_in ?? 300) * 1000 };
  try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage unavailable */ }
}

const endpoint = (p: string) => `${config.issuer!.replace(/\/$/, "")}/protocol/openid-connect/${p}`;
const redirectUri = () => `${window.location.origin}/auth/callback`;

function b64url(bytes: ArrayBuffer | Uint8Array) {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  return btoa(String.fromCharCode(...arr)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export async function login(stepUp = false) {
  const verifier = b64url(crypto.getRandomValues(new Uint8Array(32)));
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  const state = b64url(crypto.getRandomValues(new Uint8Array(16)));
  sessionStorage.setItem("qarar.pkce", JSON.stringify({ verifier, state, back: window.location.pathname + window.location.search }));
  const q = new URLSearchParams({ client_id: config.client_id, redirect_uri: redirectUri(), response_type: "code",
    scope: "openid profile", code_challenge: challenge, code_challenge_method: "S256", state });
  if (stepUp) { q.set("acr_values", "aal2"); q.set("prompt", "login"); }  // approvers: force the second factor
  window.location.assign(`${endpoint("auth")}?${q}`);
}

export async function handleCallback(): Promise<string> {
  const p = new URLSearchParams(window.location.search);
  const saved = JSON.parse(sessionStorage.getItem("qarar.pkce") || "{}");
  sessionStorage.removeItem("qarar.pkce");
  if (!p.get("code") || p.get("state") !== saved.state) throw new Error("Sign-in failed: state mismatch");
  const r = await fetch(endpoint("token"), { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "authorization_code", code: p.get("code")!, redirect_uri: redirectUri(),
      client_id: config.client_id, code_verifier: saved.verifier }) });
  if (!r.ok) throw new Error(`Sign-in failed (${r.status})`);
  save(await r.json());
  return saved.back || "/";
}

async function refresh(s: Stored): Promise<Stored | null> {
  if (!s.refresh_token) return null;
  const r = await fetch(endpoint("token"), { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "refresh_token", refresh_token: s.refresh_token, client_id: config.client_id }) });
  if (!r.ok) return null;
  save(await r.json());
  return store();
}

export async function bearer(devUser: string): Promise<string | null> {
  if (config.mode !== "oidc") return `dev:${devUser}`;
  let s = store();
  if (s && s.expires_at - Date.now() < 30_000) s = await refresh(s);
  return s?.access_token ?? null;
}

export function signedIn() { return config.mode !== "oidc" || !!store(); }

export function logout() {
  const s = store();
  sessionStorage.removeItem(KEY);
  if (config.mode === "oidc") {
    const q = new URLSearchParams({ post_logout_redirect_uri: window.location.origin, client_id: config.client_id });
    if (s?.id_token) q.set("id_token_hint", s.id_token);
    window.location.assign(`${endpoint("logout")}?${q}`);
  }
}
