"use strict";
/* Web UI for the model-swap sample. Talks only to the contract in docs/API.md:
   POST <apiBase>/invocations with an "action", answered as SSE or as {"events": [...]}.
   No framework, no build step. Model text is only ever put in the page with textContent. */

const $ = (id) => document.getElementById(id);
const KIND_LABEL = { api: "hosted API", managed: "managed (Amazon Bedrock)", local: "open weights, your hardware" };
const AUTH_KEY = "model-swap-auth"; // tokens: { token, expires }
const PKCE_KEY = "model-swap-pkce"; // { verifier, state }, only between the redirect out and back

const app = {
  cfg: { apiBase: "", invocationsPath: "/invocations", auth: { enabled: false } },
  models: [],
  mode: "toolbox",
  sessionId: "",
  busy: false,
  totals: new Map(),
  currentModel: null, // spec of the last model that answered in this session
  padProvider: null,
};

/* ------------------------------------------------------------------ auth: OAuth 2.0 code + PKCE */

const b64url = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const randomString = (n) => b64url(crypto.getRandomValues(new Uint8Array(n)));
async function challengeFor(verifier) {
  return b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
}

const auth = {
  endpoints: null,
  get enabled() { return Boolean(app.cfg.auth && app.cfg.auth.enabled); },
  redirectUri() { return app.cfg.auth.redirectUri || location.origin + location.pathname; },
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
    const url = app.cfg.auth.issuer.replace(/\/+$/, "") + "/.well-known/openid-configuration";
    const res = await fetch(url);
    if (!res.ok) throw new Error("OIDC discovery failed (" + res.status + ")");
    const found = await res.json();
    if (!found.authorization_endpoint || !found.token_endpoint) throw new Error("OIDC discovery answered without endpoints");
    this.endpoints = { authorize: found.authorization_endpoint, token: found.token_endpoint };
    return this.endpoints;
  },
  async login() {
    const a = app.cfg.auth;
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
        grant_type: "authorization_code", client_id: app.cfg.auth.clientId, code: params.get("code"),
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
    const logout = app.cfg.auth.logoutEndpoint;
    if (logout) {
      // Cognito /logout: client_id + logout_uri (must be an allowed sign-out URL of the app client).
      const q = new URLSearchParams({ client_id: app.cfg.auth.clientId, logout_uri: this.redirectUri() });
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
   MicroVM through its own CloudFront origin at broker.proxyPath (03-open-source/04-opentofu-microvm/web.tf). The token is kept in
   memory only and fetched again a minute before it expires, or when the MicroVM answers 403 or is gone. */
const microvm = {
  session: null,
  get enabled() { return Boolean(app.cfg.broker && app.cfg.broker.url); },
  async get(force) {
    if (!force && this.session && this.session.expires > Date.now() + 60_000) return this.session;
    this.session = null;
    const token = auth.token();
    if (!token) throw new HttpError(401, "Sign in first");
    for (let attempt = 0; attempt < 8; attempt++) {
      const res = await fetch(app.cfg.broker.url, { method: "POST", headers: { Authorization: "Bearer " + token } });
      if (res.ok) {
        const s = await res.json();
        // The call goes to this page's own origin, <proxyPath>/<microvm-id>, and CloudFront sends it on to the
        // MicroVM. A direct cross-origin call needs a CORS preflight, which the MicroVM endpoint rejects (no token).
        const id = new URL(s.endpoint).hostname.split(".")[0];
        this.session = { endpoint: app.cfg.broker.proxyPath + "/" + id, token: s.token, expires: Date.now() + s.expires_in * 1000 };
        return this.session;
      }
      if (res.status === 401 || res.status === 403) {
        sessionStorage.removeItem(AUTH_KEY);
        throw new HttpError(res.status, "The broker answered HTTP " + res.status);
      }
      if (res.status !== 502 && res.status !== 503) throw new HttpError(res.status, "The broker answered HTTP " + res.status);
      setStatus("Starting your MicroVM\u2026");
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
        res = await fetch(s.endpoint + app.cfg.invocationsPath, {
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
  if (app.cfg.apiBase.includes("bedrock-agentcore") && payload.session_id)
    headers["X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"] = payload.session_id.padEnd(33, "0");
  return fetch(app.cfg.apiBase.replace(/\/+$/, "") + app.cfg.invocationsPath, { method: "POST", headers, body });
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

/* ------------------------------------------------------------------ safe text rendering */

function inline(parent, text) {
  for (const part of text.split(/(`[^`]+`|\*\*[^*]+\*\*)/)) {
    if (part.startsWith("`") && part.length > 2 && part.endsWith("`")) {
      const c = document.createElement("code"); c.textContent = part.slice(1, -1); parent.append(c);
    } else if (part.startsWith("**") && part.length > 4 && part.endsWith("**")) {
      const s = document.createElement("strong"); s.textContent = part.slice(2, -2); parent.append(s);
    } else if (part) {
      parent.append(document.createTextNode(part));
    }
  }
}

// A tiny markdown subset: paragraphs, - / 1. lists, # headings (as bold), ``` fences, `code`, **bold**.
function renderMarkdown(target, text) {
  const frag = document.createDocumentFragment();
  const lines = text.split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      const code = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith("```"); i++) code.push(lines[i]);
      i++;
      const pre = document.createElement("pre"), c = document.createElement("code");
      c.textContent = code.join("\n"); pre.append(c); frag.append(pre);
    } else if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const list = document.createElement(ordered ? "ol" : "ul");
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        const li = document.createElement("li"); inline(li, lines[i].replace(/^\s*([-*]|\d+\.)\s+/, "")); list.append(li); i++;
      }
      frag.append(list);
    } else if (!line.trim()) {
      i++;
    } else {
      const heading = /^#{1,6}\s+(.*)$/.exec(line);
      const p = document.createElement("p");
      if (heading) {
        const s = document.createElement("strong"); inline(s, heading[1]); p.append(s); i++;
      } else {
        const para = [];
        while (i < lines.length && lines[i].trim() && !lines[i].trim().startsWith("```") && !/^\s*([-*]|\d+\.)\s+/.test(lines[i]) && !/^#{1,6}\s/.test(lines[i])) para.push(lines[i++]);
        inline(p, para.join("\n"));
      }
      frag.append(p);
    }
  }
  target.replaceChildren(frag);
}

/* ------------------------------------------------------------------ frog */

function frogTo(provider, motion) {
  const frog = $("frog"), pond = frog.parentElement;
  const pads = [...document.querySelectorAll(".pad")];
  pads.forEach((p) => p.classList.toggle("active", p.dataset.provider === provider));
  const pad = pads.find((p) => p.dataset.provider === provider);
  if (pad) {
    const leaf = pad.querySelector(".leaf").getBoundingClientRect(), box = pond.getBoundingClientRect();
    const x = Math.round(leaf.left - box.left + leaf.width / 2 - 24);
    const before = parseFloat(frog.style.getPropertyValue("--x"));
    // The pixel frog faces left; it turns to face the way it jumps.
    if (!Number.isNaN(before) && x !== before) frog.firstElementChild.classList.toggle("face-right", x > before);
    frog.style.setProperty("--x", x + "px");
  }
  app.padProvider = provider;
  frog.classList.remove("jump", "flip");
  void frog.offsetWidth; // restart the CSS animation
  frog.classList.add(motion || "jump");
}

/* ------------------------------------------------------------------ view helpers */

const modelInfo = (spec) => app.models.find((m) => m.spec === spec);
const modelLabel = (spec) => (modelInfo(spec) ? modelInfo(spec).label : spec);

function setStatus(text, bad) { const s = $("status"); s.textContent = text; s.classList.toggle("bad", Boolean(bad)); }

function kindBadge(kind) {
  const b = document.createElement("span"); b.className = "badge " + kind; b.textContent = KIND_LABEL[kind] || kind; return b;
}

function scrollDown() { const log = $("log"); log.scrollTop = log.scrollHeight; }

function addEmptyHint() {
  const p = document.createElement("p"); p.className = "empty";
  p.textContent = "Ask something, then pick another model in the list below and ask again. The new model answers from the same conversation.";
  $("log").replaceChildren(p);
}

function addUser(text) {
  const hint = $("log").querySelector(".empty"); if (hint) hint.remove();
  const d = document.createElement("div"); d.className = "msg user"; d.textContent = text; $("log").append(d);
}

function addDivider(from, to, kept) {
  const d = document.createElement("div"); d.className = "divider"; d.setAttribute("role", "separator");
  const s = document.createElement("span");
  s.textContent = "Switched from " + modelLabel(from) + " to " + modelLabel(to) + " \u00b7 " + kept + " messages kept";
  d.append(s); return d;
}

function newAgentCard(spec) {
  const card = document.createElement("div"); card.className = "msg agent";
  const who = document.createElement("div"); who.className = "who";
  const name = document.createElement("strong"); name.textContent = modelLabel(spec);
  who.append(name); const info = modelInfo(spec); if (info) who.append(kindBadge(info.kind));
  const tools = document.createElement("div"); tools.className = "tools";
  const body = document.createElement("div"); body.className = "body cursor";
  const foot = document.createElement("div"); foot.className = "foot";
  card.append(who, tools, body, foot);
  return { card, tools, body, foot, text: "", toolEls: new Map(), pending: false };
}

function renderTotals() {
  const tbody = $("totals").tBodies[0]; tbody.replaceChildren();
  let anyHidden = false;
  for (const [spec, t] of app.totals) {
    const tr = tbody.insertRow();
    tr.insertCell().textContent = modelLabel(spec);
    tr.insertCell().textContent = String(t.turns);
    const info = modelInfo(spec);
    if (info && !info.show_tokens) {
      anyHidden = true;
      tr.insertCell().textContent = "hidden"; tr.insertCell().textContent = "n/a";
    } else {
      tr.insertCell().textContent = t.input + " / " + t.output;
      tr.insertCell().textContent = t.unpriced ? "no price data" : t.cost.toFixed(6);
    }
  }
  $("totals-note").textContent = anyHidden ? "Tokens and cost are hidden for open-weights models that run on your own hardware." : "";
}

/* ------------------------------------------------------------------ one turn */

function onTurnEvent(ev, view, anchor) {
  switch (ev.type) {
    case "model_switched":
      anchor.before(addDivider(ev.from, ev.to, ev.messages_kept));
      { const info = modelInfo(ev.to); if (info && info.provider !== app.padProvider) frogTo(info.provider, "jump"); }
      break;
    case "text":
      view.text += ev.text; schedule(view); break;
    case "tool_use": {
      const d = document.createElement("details"); d.className = "tool";
      const sum = document.createElement("summary");
      const st = document.createElement("span"); st.className = "state"; st.textContent = "running";
      sum.append(document.createTextNode("tool " + ev.name + " "), st);
      const pre = document.createElement("pre"); pre.textContent = "input: " + JSON.stringify(ev.input || {});
      d.append(sum, pre); view.tools.append(d); view.toolEls.set(ev.id, { pre, st, input: pre.textContent });
      break;
    }
    case "tool_result": {
      const t = view.toolEls.get(ev.id);
      if (t) {
        const ok = ev.status === "success";
        t.st.textContent = ok ? "done" : "failed"; t.st.className = "state " + (ok ? "ok" : "fail");
        t.pre.textContent = t.input + "\nresult: " + ev.text;
      }
      break;
    }
    case "result":
      if (ev.stop_reason && ev.stop_reason !== "end_turn") view.stop = ev.stop_reason; break;
    case "metrics": onMetrics(ev, view); break;
    case "error": throw new Error(ev.message);
    default: break; // events this page does not show (docs/API.md may add more)
  }
}

function schedule(view) {
  if (view.pending) return;
  view.pending = true;
  requestAnimationFrame(() => { view.pending = false; renderMarkdown(view.body, view.text); scrollDown(); });
}

function onMetrics(ev, view) {
  app.currentModel = ev.model;
  const parts = [(ev.latency_ms / 1000).toFixed(1) + " s", ev.messages + " messages in context"];
  const t = app.totals.get(ev.model) || { turns: 0, input: 0, output: 0, cost: 0 };
  t.turns += 1;
  if (ev.show_tokens) {
    let i = 0, o = 0;
    // inputTokens excludes cached tokens; the price covers them, so the UI counts all input.
    for (const u of ev.usage_by_model || []) { i += (u.inputTokens || 0) + (u.cacheReadInputTokens || 0) + (u.cacheWriteInputTokens || 0); o += u.outputTokens || 0; }
    t.input += i; t.output += o;
    // cost_usd is null when the price list has no entry for the model: say so, never show $0.
    if (ev.cost_usd == null) t.unpriced = true; else t.cost += ev.cost_usd;
    parts.push(i + " tokens in", o + " tokens out", ev.cost_usd == null ? "no price data" : "$" + ev.cost_usd.toFixed(6));
  } else {
    parts.push("tokens hidden (local model)");
  }
  if (view.stop) parts.push("stopped: " + view.stop);
  app.totals.set(ev.model, t);
  for (const text of parts) { const s = document.createElement("span"); s.textContent = text; view.foot.append(s); }
  $("context").textContent = ev.messages + " messages kept in this session, about " + ev.context_size + " tokens of context.";
  renderTotals();
}

async function send(prompt) {
  const spec = $("model").value;
  setBusy(true); setStatus("Waiting for " + modelLabel(spec) + "\u2026");
  addUser(prompt);
  const view = newAgentCard(spec);
  $("log").append(view.card); scrollDown();
  const anchor = view.card;
  try {
    for await (const ev of invoke({ action: "turn", session_id: app.sessionId, prompt, mode: app.mode, model: spec })) onTurnEvent(ev, view, anchor);
    setStatus("");
  } catch (err) {
    view.card.classList.add("error");
    const msg = document.createElement("p"); msg.textContent = describeError(err); view.body.before(msg);
    setStatus(describeError(err), true);
    if (err.status === 401 || err.status === 403) showAuth();
  } finally {
    view.body.classList.remove("cursor");
    renderMarkdown(view.body, view.text);
    setBusy(false); scrollDown();
    if (!view.text && !view.tools.children.length && !view.card.classList.contains("error")) view.body.textContent = "(no text)";
    $("prompt").focus();
  }
}

function describeError(err) {
  if (err instanceof HttpError && (err.status === 401 || err.status === 403)) return "Not authorized (HTTP " + err.status + "). Sign in again.";
  return err.message || String(err);
}

function lock() { setBusy(true); $("send").textContent = "Send"; } // disabled, but not "working"

function setBusy(busy) {
  app.busy = busy;
  for (const id of ["send", "mode", "new-session", "model"]) $(id).disabled = busy;
  $("send").textContent = busy ? "Working\u2026" : "Send";
}

/* ------------------------------------------------------------------ session, models, panels */

function newSession(motion) {
  app.sessionId = "web-" + randomString(9);
  $("session-id").textContent = app.sessionId;
  app.totals = new Map(); app.currentModel = null;
  renderTotals(); addEmptyHint();
  $("context").textContent = "No messages yet.";
  const info = modelInfo($("model").value);
  if (info) frogTo(info.provider, motion || "jump");
  loadAgentPanel();
}

function fillModels(listing) {
  app.models = listing.models;
  const sel = $("model"); sel.replaceChildren();
  for (const m of app.models) {
    const o = document.createElement("option"); o.value = m.spec;
    o.textContent = m.label + (m.available ? "" : " \u2014 not available"); o.disabled = !m.available;
    sel.append(o);
  }
  const def = app.models.find((m) => m.spec === listing.default && m.available) || app.models.find((m) => m.available);
  if (def) sel.value = def.spec;
  // One lily pad per provider, in the order the allowlist lists them.
  const pads = $("pads"); pads.replaceChildren();
  for (const provider of [...new Set(app.models.map((m) => m.provider))]) {
    const li = document.createElement("li"); li.className = "pad"; li.dataset.provider = provider;
    const leaf = document.createElement("span"); leaf.className = "leaf";
    const name = document.createElement("span"); name.className = "name"; name.textContent = provider; // the id the server lists; the `models` event has no provider label
    const kind = document.createElement("small"); kind.textContent = KIND_LABEL[app.models.find((m) => m.provider === provider).kind] || "";
    name.append(kind); li.append(leaf, name); pads.append(li);
  }
  pads.style.setProperty("grid-template-columns", "repeat(" + pads.children.length + ", 1fr)");
  showKind();
}

function showKind() {
  const info = modelInfo($("model").value);
  $("model-kind").textContent = info ? KIND_LABEL[info.kind] + (info.show_tokens ? "" : "; tokens hidden") : "";
}

async function loadAgentPanel() {
  const tools = $("tools"), skills = $("skills");
  try {
    const doc = await callOnce({ action: "agent", mode: app.mode });
    fillList(tools, doc.tools, "No tools.");
    fillList(skills, doc.skills, "No skills in this mode. Builder mode loads them on demand.");
  } catch (err) {
    fillList(tools, [], describeError(err)); fillList(skills, [], "");
  }
}

function fillList(ul, items, emptyText) {
  ul.replaceChildren();
  if (!items.length) { const li = document.createElement("li"); li.className = "none"; li.textContent = emptyText; ul.append(li); return; }
  for (const item of items) {
    const li = document.createElement("li");
    const n = document.createElement("strong"); n.textContent = item.name;
    const d = document.createElement("span");
    const first = String(item.description || "").split("\n")[0];
    d.textContent = first.length > 150 ? first.slice(0, 147) + "\u2026" : first;
    li.append(n, d); ul.append(li);
  }
}

function showAuth() {
  if (!auth.enabled) return;
  const signedIn = Boolean(auth.token());
  $("auth-box").hidden = false;
  $("auth-state").textContent = signedIn ? "Signed in" : "Not signed in";
  $("auth-button").textContent = signedIn ? "Sign out" : "Sign in";
}

/* ------------------------------------------------------------------ start */

async function start() {
  try {
    const res = await fetch("config.json", { cache: "no-store" });
    if (res.ok) app.cfg = { ...app.cfg, ...(await res.json()) };
  } catch { /* no config.json: same-origin API, no auth */ }

  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = $("prompt").value.trim();
    if (!text || app.busy) return;
    $("prompt").value = ""; send(text);
  });
  $("prompt").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
  });
  $("model").addEventListener("change", () => {
    showKind();
    const info = modelInfo($("model").value);
    if (info) frogTo(info.provider, "jump");
  });
  $("mode").addEventListener("change", () => {
    app.mode = $("mode").value;
    newSession("flip"); // a mode change needs a new session id (docs/API.md)
    setStatus("New session in " + app.mode + " mode.");
  });
  $("new-session").addEventListener("click", () => { newSession("jump"); setStatus(""); });
  $("auth-button").addEventListener("click", () => {
    (auth.token() ? auth.logout() : auth.login()).catch((e) => setStatus(describeError(e), true));
  });
  window.addEventListener("resize", () => { if (app.padProvider) frogTo(app.padProvider, "none"); });

  try {
    if (auth.enabled) await auth.finishLogin();
  } catch (err) { setStatus(describeError(err), true); }
  showAuth();

  if (auth.enabled && !auth.token()) {
    lock(); $("mode").disabled = false; $("auth-button").disabled = false;
    if (!$("status").textContent) setStatus("Sign in to start.");
    addEmptyHint(); renderTotals();
    return;
  }
  try {
    fillModels(await callOnce({ action: "models" }));
  } catch (err) {
    setStatus("Could not load the model list: " + describeError(err), true);
    lock(); $("auth-button").disabled = false; showAuth(); addEmptyHint();
    return;
  }
  newSession("jump");
}

start();
