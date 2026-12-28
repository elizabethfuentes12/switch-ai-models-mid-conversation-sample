"use strict";
/* Shared transport for index.html and compare.html: config, sign-in (OAuth code + PKCE), the MicroVM broker,
   and invoke(), which yields the wire events of docs/API.md whether the server streams SSE or returns JSON.
   No framework, no build step. */

const AUTH_KEY = "model-swap-auth"; // tokens: { token, expires }
const PKCE_KEY = "model-swap-pkce"; // { verifier, state }, only between the redirect out and back

const net = {
  cfg: { apiBase: "", invocationsPath: "/invocations", auth: { enabled: false } },
  status: () => {}, // a page sets this to show "Starting your MicroVM..."
  async loadConfig() {
    try {
      const res = await fetch("config.json", { cache: "no-store" });
      if (res.ok) this.cfg = { ...this.cfg, ...(await res.json()) };
    } catch { /* no config.json: same-origin API, no auth */ }
  },
};

/* ------------------------------------------------------------------ auth: OAuth 2.0 code + PKCE */

/* Numbers shared by both pages. */
const median = (xs) => {
  if (!xs.length) return null;
  const a = [...xs].sort((x, y) => x - y), m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
};
const seconds = (ms) => (ms == null ? "n/a" : (ms / 1000).toFixed(1) + " s");

const b64url = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const randomString = (n) => b64url(crypto.getRandomValues(new Uint8Array(n)));
async function challengeFor(verifier) {
  return b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
}

const auth = {
  endpoints: null,
  get enabled() { return Boolean(net.cfg.auth && net.cfg.auth.enabled); },
  redirectUri() { return net.cfg.auth.redirectUri || location.origin + location.pathname; },
  // The access token lives in sessionStorage: it survives a reload of this tab, disappears when
  // the tab closes, and is never shared with other tabs. No refresh token is kept; an expired
  // token sends the user through the hosted sign-in again (silent while the IdP session lives).
  token() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(AUTH_KEY) || "null");
      if (saved && saved.expires > Date.now() + 10_000) return saved.token;
    } catch { /* fall through */ }
    sessionStorage.removeItem(AUTH_KEY);
    return null;
  },
  async discover() {
    if (this.endpoints) return this.endpoints;
    // OIDC Discovery: the issuer publishes the authorization and token endpoints. Cognito documents
    // both there (federation-endpoints page) but not an end-session endpoint, so sign-out uses
    // the optional "logoutEndpoint" from config.json.
    const url = net.cfg.auth.issuer.replace(/\/+$/, "") + "/.well-known/openid-configuration";
    const res = await fetch(url);
    if (!res.ok) throw new Error("OIDC discovery failed (" + res.status + ")");
    const found = await res.json();
    if (!found.authorization_endpoint || !found.token_endpoint) throw new Error("OIDC discovery answered without endpoints");
    this.endpoints = { authorize: found.authorization_endpoint, token: found.token_endpoint };
    return this.endpoints;
  },
  async login() {
    const a = net.cfg.auth;
    const ep = await this.discover();
    const verifier = randomString(48), state = randomString(16);
    sessionStorage.setItem(PKCE_KEY, JSON.stringify({ verifier, state }));
    const q = new URLSearchParams({
      response_type: "code", client_id: a.clientId, redirect_uri: this.redirectUri(),
      scope: a.scope || "openid", state, code_challenge: await challengeFor(verifier), code_challenge_method: "S256",
    });
    location.assign(ep.authorize + "?" + q);
  },
  // Called on page load: finishes the redirect back (?code=...&state=...) if there is one.
  async finishLogin() {
    const params = new URLSearchParams(location.search);
    if (!params.has("code") && !params.has("error")) return;
    const saved = JSON.parse(sessionStorage.getItem(PKCE_KEY) || "null");
    sessionStorage.removeItem(PKCE_KEY);
    history.replaceState(null, "", location.pathname); // the code must not stay in the URL
    if (params.has("error")) throw new Error("Sign-in failed: " + params.get("error"));
    if (!saved || saved.state !== params.get("state")) throw new Error("Sign-in failed: state mismatch");
    const ep = await this.discover();
    const res = await fetch(ep.token, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code", client_id: net.cfg.auth.clientId, code: params.get("code"),
        redirect_uri: this.redirectUri(), code_verifier: saved.verifier,
      }),
    });
    if (!res.ok) throw new Error("Sign-in failed: token endpoint answered " + res.status);
    const t = await res.json();
    // The access token is what the API authorizers check (API Gateway scope check, AgentCore client_id).
    if (!t.access_token) throw new Error("Sign-in failed: no access token returned");
    sessionStorage.setItem(AUTH_KEY, JSON.stringify({ token: t.access_token, expires: Date.now() + (t.expires_in || 3600) * 1000 }));
  },
  async logout() {
    sessionStorage.removeItem(AUTH_KEY);
    const logout = net.cfg.auth.logoutEndpoint;
    if (logout) {
      // Cognito /logout: client_id + logout_uri (must be an allowed sign-out URL of the app client).
      const q = new URLSearchParams({ client_id: net.cfg.auth.clientId, logout_uri: this.redirectUri() });
      location.assign(logout + "?" + q);
    } else {
      location.reload();
    }
  },
};

/* ------------------------------------------------------------------ transport */

class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function* sseEvents(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buf += value.replace(/\r\n/g, "\n");
    let cut;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      const data = block.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).replace(/^ /, "")).join("\n");
      if (data) yield JSON.parse(data); // comment lines (": ping") have no data line and are skipped
    }
    if (done) return;
  }
}

/* Lambda MicroVMs target (config "broker"): the broker, behind the same Cognito sign-in, returns this
   user's own MicroVM endpoint and a MicroVM auth token (30 minutes, app port only). The page reaches that
   MicroVM through its own CloudFront origin at broker.proxyPath (03-open-source/opentofu/web.tf). The token is kept in
   memory only and fetched again a minute before it expires, or when the MicroVM answers 403 or is gone. */
const microvm = {
  session: null,
  get enabled() { return Boolean(net.cfg.broker && net.cfg.broker.url); },
  async get(force) {
    if (!force && this.session && this.session.expires > Date.now() + 60_000) return this.session;
    this.session = null;
    const token = auth.token();
    if (!token) throw new HttpError(401, "Sign in first");
    for (let attempt = 0; attempt < 8; attempt++) {
      const res = await fetch(net.cfg.broker.url, { method: "POST", headers: { Authorization: "Bearer " + token } });
      if (res.ok) {
        const s = await res.json();
        // The call goes to this page's own origin, <proxyPath>/<microvm-id>, and CloudFront sends it on to the
        // MicroVM. A direct cross-origin call needs a CORS preflight, which the MicroVM endpoint rejects (no token).
        const id = new URL(s.endpoint).hostname.split(".")[0];
        this.session = { endpoint: net.cfg.broker.proxyPath + "/" + id, token: s.token, expires: Date.now() + s.expires_in * 1000 };
        return this.session;
      }
      if (res.status === 401 || res.status === 403) {
        sessionStorage.removeItem(AUTH_KEY);
        throw new HttpError(res.status, "The broker answered HTTP " + res.status);
      }
      if (res.status !== 502 && res.status !== 503) throw new HttpError(res.status, "The broker answered HTTP " + res.status);
      net.status("Starting your MicroVM\u2026");
      await new Promise((r) => setTimeout(r, 5000));
    }
    throw new HttpError(503, "Your MicroVM did not start; try again in a minute");
  },
};

async function post(payload) {
  const headers = { "Content-Type": "application/json", Accept: "text/event-stream, application/json" };
  const body = JSON.stringify(payload);
  if (microvm.enabled) {
    for (const force of [false, true]) {
      const s = await microvm.get(force);
      let res = null;
      try {
        res = await fetch(s.endpoint + net.cfg.invocationsPath, {
          method: "POST", headers: { ...headers, "X-aws-proxy-auth": s.token }, body,
        });
      } catch (err) { if (force) throw err; continue; } // MicroVM gone (8 h limit): ask the broker again
      if (!force && (res.status === 403 || res.status === 404 || res.status === 502)) continue;
      return res;
    }
  }
  if (auth.enabled) {
    const token = auth.token();
    if (!token) throw new HttpError(401, "Sign in first");
    headers.Authorization = "Bearer " + token;
  }
  // AgentCore routes a request to the microVM of its runtime session id (at least 33 characters), so the
  // conversation keeps the same workspace files; the other targets ignore the header.
  if (net.cfg.apiBase.includes("bedrock-agentcore") && payload.session_id)
    headers["X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"] = payload.session_id.padEnd(33, "0");
  return fetch(net.cfg.apiBase.replace(/\/+$/, "") + net.cfg.invocationsPath, { method: "POST", headers, body });
}

// Sends one request and yields wire events, whether the deployment streams SSE or returns JSON.
async function* invoke(payload) {
  const res = await post(payload);
  if (!res.ok) {
    if (res.status === 401 || res.status === 403) {
      if (microvm.enabled) microvm.session = null; else sessionStorage.removeItem(AUTH_KEY);
    }
    throw new HttpError(res.status, "The server answered HTTP " + res.status);
  }
  const type = res.headers.get("Content-Type") || "";
  if (type.includes("text/event-stream")) {
    yield* sseEvents(res.body);
  } else {
    const doc = await res.json();
    for (const event of doc.events || []) yield event;
  }
}

async function callOnce(payload) {
  let last = null;
  for await (const event of invoke(payload)) last = event;
  if (!last || last.type === "error") throw new Error(last ? last.message : "Empty answer");
  return last;
}
