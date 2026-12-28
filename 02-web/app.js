"use strict";
/* Web UI for the model-swap sample (transport and sign-in: client.js). Talks only to the contract in docs/API.md:
   POST <apiBase>/invocations with an "action", answered as SSE or as {"events": [...]}.
   No framework, no build step. Model text is only ever put in the page with textContent. */

const $ = (id) => document.getElementById(id);
const KIND_LABEL = { api: "hosted API", managed: "managed (Amazon Bedrock)", local: "open weights, your hardware" };

const app = {
  models: [],
  mode: "toolbox",
  sessionId: "",
  busy: false,
  totals: new Map(),
  currentModel: null, // spec of the last model that answered in this session
  padProvider: null,
};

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

// The model list loads only after sign-in (and, on MicroVMs, after the broker starts the user's MicroVM), so
// the empty select says why it is empty instead of looking broken.
function modelPlaceholder(text) {
  const o = document.createElement("option"); o.textContent = text; o.disabled = true; o.selected = true;
  $("model").replaceChildren(o);
}

function addSignInHint() {
  const p = document.createElement("div"); p.className = "empty signin";
  const t = document.createElement("p"); t.textContent = "Sign in to start. The models load after you sign in.";
  const b = document.createElement("button"); b.type = "button"; b.textContent = "Sign in";
  b.addEventListener("click", () => auth.login().catch((e) => setStatus(describeError(e), true)));
  p.append(t, b); $("log").replaceChildren(p);
}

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
    tr.insertCell().textContent = seconds(median(t.latency));
    tr.insertCell().textContent = seconds(median(t.firstText));
    const info = modelInfo(spec);
    if (info && !info.show_tokens) {
      anyHidden = true;
      for (const text of ["hidden", "hidden", "n/a"]) tr.insertCell().textContent = text;
    } else {
      tr.insertCell().textContent = t.tokenMs > 0 ? "~" + (t.tokenOut / (t.tokenMs / 1000)).toFixed(0) : "n/a";
      tr.insertCell().textContent = t.input + " / " + t.output;
      tr.insertCell().textContent = t.unpriced ? "no price data" : t.cost.toFixed(6);
    }
  }
  const notes = ["Times are medians per turn, measured in this browser from Send: to the first text, and to the end of the answer. Tokens/s is output tokens over the whole turn time, so tool calls lower it (approximate)."];
  if (anyHidden) notes.push("Tokens, tokens/s and cost are hidden for open-weights models that run on your own hardware.");
  $("totals-note").textContent = app.totals.size ? notes.join(" ") : "";
}

/* ------------------------------------------------------------------ one turn */

function onTurnEvent(ev, view, anchor) {
  switch (ev.type) {
    case "model_switched":
      anchor.before(addDivider(ev.from, ev.to, ev.messages_kept));
      { const info = modelInfo(ev.to); if (info && info.provider !== app.padProvider) frogTo(info.provider, "jump"); }
      break;
    case "text":
      if (view.firstText == null) view.firstText = performance.now() - view.t0;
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
  // Same clock as first text: Send to the end of the turn (metrics is the last event).
  const ms = performance.now() - view.t0;
  const parts = [(ms / 1000).toFixed(1) + " s", ev.messages + " messages in context"];
  const t = app.totals.get(ev.model) || { turns: 0, input: 0, output: 0, cost: 0, latency: [], firstText: [], tokenOut: 0, tokenMs: 0 };
  t.turns += 1;
  t.latency.push(ms);
  if (view.firstText != null) t.firstText.push(view.firstText);
  if (ev.show_tokens) {
    let i = 0, o = 0;
    // inputTokens excludes cached tokens; the price covers them, so the UI counts all input.
    for (const u of ev.usage_by_model || []) { i += (u.inputTokens || 0) + (u.cacheReadInputTokens || 0) + (u.cacheWriteInputTokens || 0); o += u.outputTokens || 0; }
    t.input += i; t.output += o;
    if (o > 0) { t.tokenOut += o; t.tokenMs += ms; }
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
  view.t0 = performance.now(); view.firstText = null;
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
  net.status = setStatus;
  await net.loadConfig();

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
    modelPlaceholder("Sign in to choose a model");
    addSignInHint(); renderTotals(); // the hint says it; a sign-in error stays in the status line
    return;
  }
  lock(); modelPlaceholder("Loading the models\u2026");
  if (!$("status").textContent) setStatus("Loading the models\u2026");
  try {
    fillModels(await callOnce({ action: "models" }));
    setBusy(false); setStatus("");
  } catch (err) {
    modelPlaceholder("Models not loaded");
    setStatus("Could not load the model list: " + describeError(err) + " Reload the page to try again.", true);
    lock(); $("auth-button").disabled = false; showAuth(); addEmptyHint();
    return;
  }
  newSession("jump");
}

start();
