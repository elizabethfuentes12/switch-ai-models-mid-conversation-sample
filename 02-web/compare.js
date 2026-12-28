"use strict";
/* Compare page: runs (model, prompt, run) as separate sessions and summarizes them.
   Transport and sign-in come from client.js. Model text is only put in the page with textContent. */

const $ = (id) => document.getElementById(id);
const MAX_PROMPTS = 10, MAX_CALLS = 100;
const EXAMPLES = [
  "Check this Python for syntax errors and fix them: def add(a, b) return a + b",
  "Which Amazon S3 storage class is the cheapest for data read about once a year? Check the AWS documentation.",
].join("\n");

const cmp = { models: [], running: false, stop: false, last: null };

/* ------------------------------------------------------------------ numbers */

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const usd = (v) => (v == null ? "n/a" : "$" + v.toFixed(6));
const info = (spec) => cmp.models.find((m) => m.spec === spec);
const label = (spec) => (info(spec) ? info(spec).label : spec);

/* ------------------------------------------------------------------ one call */

// One turn in its own new session. Never throws: an error is data in the result.
async function runOne(job, mode) {
  const r = {
    model: job.model, prompt: job.prompt, promptIndex: job.promptIndex, run: job.run,
    session_id: "cmp-" + randomString(9), ok: false, error: null, answer: "", tools: [],
    latency_ms: null, first_text_ms: null, show_tokens: null, input_tokens: null, output_tokens: null, cost_usd: null, messages: null,
  };
  const t0 = performance.now();
  const open = new Map();
  try {
    for await (const ev of invoke({ action: "turn", session_id: r.session_id, prompt: job.prompt, mode, model: job.model })) {
      if (ev.type === "text") {
        if (r.first_text_ms == null) r.first_text_ms = performance.now() - t0;
        r.answer += ev.text;
      } else if (ev.type === "tool_use") {
        const t = { name: ev.name, input: ev.input || {}, status: "running" };
        r.tools.push(t); open.set(ev.id, t);
      } else if (ev.type === "tool_result") {
        const t = open.get(ev.id); if (t) t.status = ev.status || "done";
      } else if (ev.type === "metrics") {
        // Same clock as first text: Send to the end of the turn, including the agent build of a new session.
        r.latency_ms = performance.now() - t0; r.messages = ev.messages; r.show_tokens = ev.show_tokens;
        if (ev.show_tokens) {
          let i = 0, o = 0;
          for (const u of ev.usage_by_model || []) { i += (u.inputTokens || 0) + (u.cacheReadInputTokens || 0) + (u.cacheWriteInputTokens || 0); o += u.outputTokens || 0; }
          r.input_tokens = i; r.output_tokens = o; r.cost_usd = ev.cost_usd == null ? null : ev.cost_usd;
        }
      } else if (ev.type === "error") {
        throw new Error(ev.message);
      }
    }
    r.ok = r.latency_ms != null;
    if (!r.ok) r.error = "The answer ended without a metrics event";
  } catch (err) {
    r.error = err.message || String(err);
  }
  if (r.latency_ms == null) r.latency_ms = performance.now() - t0; // failed calls still show how long they took
  return r;
}

async function runAll(jobs, mode, limit, onDone) {
  const results = new Array(jobs.length);
  let next = 0;
  const worker = async () => {
    while (!cmp.stop && next < jobs.length) {
      const i = next++;
      results[i] = await runOne(jobs[i], mode);
      onDone(results[i]);
    }
  };
  await Promise.all(Array.from({ length: limit }, worker));
  return results.filter(Boolean);
}

/* ------------------------------------------------------------------ summary */

function summarize(results, specs) {
  return specs.map((spec) => {
    const rs = results.filter((r) => r.model === spec), good = rs.filter((r) => r.ok);
    const tokens = good.filter((r) => r.show_tokens);
    const priced = tokens.filter((r) => r.cost_usd != null);
    const tools = {};
    for (const r of rs) for (const t of r.tools) tools[t.name] = (tools[t.name] || 0) + 1;
    const lat = good.map((r) => r.latency_ms), first = good.filter((r) => r.first_text_ms != null).map((r) => r.first_text_ms);
    return {
      model: spec, calls: rs.length, ok: good.length,
      latency: { median: median(lat), min: lat.length ? Math.min(...lat) : null, max: lat.length ? Math.max(...lat) : null },
      first_text: { median: median(first), min: first.length ? Math.min(...first) : null, max: first.length ? Math.max(...first) : null },
      tokens_per_s: median(tokens.filter((r) => r.output_tokens > 0 && r.latency_ms > 0).map((r) => r.output_tokens / (r.latency_ms / 1000))),
      hidden: good.length > 0 && tokens.length === 0,
      input_total: tokens.length ? sum(tokens.map((r) => r.input_tokens)) : null,
      output_total: tokens.length ? sum(tokens.map((r) => r.output_tokens)) : null,
      input_per_turn: tokens.length ? sum(tokens.map((r) => r.input_tokens)) / tokens.length : null,
      output_per_turn: tokens.length ? sum(tokens.map((r) => r.output_tokens)) / tokens.length : null,
      cost_total: priced.length ? sum(priced.map((r) => r.cost_usd)) : null,
      cost_per_turn: priced.length ? sum(priced.map((r) => r.cost_usd)) / priced.length : null,
      unpriced: tokens.length > priced.length,
      tools,
    };
  });
}

/* ------------------------------------------------------------------ rendering */

function cell(tr, text, cls, header) {
  const c = document.createElement(header ? "th" : "td"); c.textContent = text;
  if (cls) c.className = cls;
  if (header) c.scope = "col";
  tr.append(c); return c;
}

function renderSummary(rows) {
  const t = $("summary"); t.replaceChildren();
  const cap = t.createCaption(); cap.className = "sr-only"; cap.textContent = "Summary per model";
  const head = t.createTHead().insertRow();
  for (const [h, num] of [["Model"], ["Success", 1], ["Time median", 1], ["Time min", 1], ["Time max", 1], ["First text median", 1], ["First text min", 1], ["First text max", 1],
    ["Tokens/s median (approx.)", 1], ["Tokens in/out, total", 1], ["Tokens in/out, per turn", 1], ["Cost total", 1], ["Cost per turn", 1], ["Tools called"]])
    cell(head, h, num ? "num" : "", true);
  const body = t.createTBody();
  for (const s of rows) {
    const tr = body.insertRow();
    const th = document.createElement("th"); th.scope = "row"; th.textContent = label(s.model); tr.append(th);
    cell(tr, s.ok + "/" + s.calls + " (" + Math.round((100 * s.ok) / (s.calls || 1)) + "%)", "num");
    cell(tr, seconds(s.latency.median), "num"); cell(tr, seconds(s.latency.min), "num"); cell(tr, seconds(s.latency.max), "num");
    cell(tr, seconds(s.first_text.median), "num"); cell(tr, seconds(s.first_text.min), "num"); cell(tr, seconds(s.first_text.max), "num");
    if (s.hidden) {
      for (const x of ["hidden", "hidden", "hidden", "n/a", "n/a"]) cell(tr, x, "num");
    } else {
      cell(tr, s.tokens_per_s == null ? "n/a" : "~" + s.tokens_per_s.toFixed(0), "num");
      cell(tr, s.input_total == null ? "n/a" : s.input_total + " / " + s.output_total, "num");
      cell(tr, s.input_per_turn == null ? "n/a" : s.input_per_turn.toFixed(0) + " / " + s.output_per_turn.toFixed(0), "num");
      cell(tr, s.cost_total == null ? "no price data" : usd(s.cost_total) + (s.unpriced ? " (partial)" : ""), "num");
      cell(tr, s.cost_per_turn == null ? "n/a" : usd(s.cost_per_turn), "num");
    }
    cell(tr, Object.entries(s.tools).map(([n, c]) => n + " \u00d7" + c).join(", ") || "none");
  }
}

// A bar per model with its value written next to it, so the number never depends on the bar length.
function renderBars(el, rows, pick, fmt) {
  el.replaceChildren();
  const vals = rows.map(pick), top = Math.max(0, ...vals.filter((v) => v != null));
  rows.forEach((s, i) => {
    const name = document.createElement("div"); name.textContent = label(s.model); name.setAttribute("role", "listitem");
    const track = document.createElement("div"); track.className = "track";
    const fill = document.createElement("span"); fill.className = "fill";
    fill.style.width = vals[i] != null && top > 0 ? Math.max(1, (80 * vals[i]) / top) + "%" : "0";
    const val = document.createElement("span"); val.className = "val"; val.textContent = fmt(vals[i]);
    track.append(fill, val); el.append(name, track);
  });
}

function renderDetail(results, prompts, specs) {
  const root = $("detail"); root.replaceChildren();
  prompts.forEach((prompt, pi) => {
    const h = document.createElement("h4"); h.textContent = "Prompt " + (pi + 1) + ": " + prompt; h.style.margin = "14px 0 4px";
    root.append(h);
    for (const spec of specs) {
      for (const r of results.filter((x) => x.promptIndex === pi && x.model === spec).sort((a, b) => a.run - b.run)) {
        const d = document.createElement("details"); d.className = "ans";
        const head = document.createElement("summary");
        const bits = [label(spec), "run " + r.run, r.ok ? "ok" : "ERROR", seconds(r.latency_ms), "first text " + seconds(r.first_text_ms)];
        if (r.show_tokens) bits.push(r.input_tokens + " in / " + r.output_tokens + " out", r.cost_usd == null ? "no price data" : usd(r.cost_usd));
        else if (r.ok) bits.push("tokens hidden");
        head.textContent = bits.join(" \u00b7 "); if (!r.ok) head.className = "err";
        d.append(head);
        if (r.error) { const p = document.createElement("pre"); p.className = "err"; p.textContent = "Error: " + r.error; d.append(p); }
        if (r.tools.length) {
          const p = document.createElement("pre");
          p.textContent = "Tool calls:\n" + r.tools.map((t) => "- " + t.name + " (" + t.status + ") " + JSON.stringify(t.input)).join("\n");
          d.append(p);
        }
        const a = document.createElement("pre"); a.textContent = r.answer || "(no text)"; d.append(a);
        root.append(d);
      }
    }
  });
}

function showResults(run) {
  const rows = summarize(run.results, run.models);
  $("results").hidden = false;
  $("runmeta").textContent = "Run at " + new Date(run.started).toLocaleString() + " \u00b7 mode " + run.mode + " \u00b7 " + run.results.length + " calls \u00b7 " + run.prompts.length + " prompts \u00b7 " + run.runs + " run(s) per model and prompt" + (run.stopped ? " \u00b7 stopped early" : "");
  renderSummary(rows);
  renderBars($("chart-latency"), rows, (s) => s.latency.median, seconds);
  renderBars($("chart-cost"), rows, (s) => s.cost_per_turn, (v) => (v == null ? "n/a" : usd(v)));
  renderDetail(run.results, run.prompts, run.models);
}

/* ------------------------------------------------------------------ export */

function download(name, type, text) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a"); a.href = url; a.download = name; document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const stamp = () => new Date(cmp.last.started).toISOString().replace(/[:.]/g, "-").slice(0, 19);

// A cell that starts with = + - @ would run as a formula in a spreadsheet: prefix it with an apostrophe.
function csvCell(v) {
  let s = v == null ? "" : String(v);
  if (typeof v === "string" && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

function toCsv(run) {
  const cols = ["model", "prompt_index", "prompt", "run", "ok", "error", "latency_ms", "first_text_ms", "input_tokens", "output_tokens", "cost_usd", "tools", "answer"];
  const lines = [cols.join(",")];
  for (const r of run.results) {
    lines.push([r.model, r.promptIndex + 1, r.prompt, r.run, r.ok, r.error, Math.round(r.latency_ms), r.first_text_ms == null ? "" : Math.round(r.first_text_ms),
      r.input_tokens, r.output_tokens, r.cost_usd, r.tools.map((t) => t.name).join(" "), r.answer].map(csvCell).join(","));
  }
  return lines.join("\n") + "\n";
}

/* ------------------------------------------------------------------ form */

const promptLines = () => $("prompts").value.split("\n").map((l) => l.trim()).filter(Boolean);
const chosen = () => [...document.querySelectorAll("#models input:checked")].map((i) => i.value);
const runsValue = () => Math.min(5, Math.max(1, parseInt($("runs").value, 10) || 1));

function refresh() {
  const m = chosen().length, p = promptLines().length, r = runsValue(), calls = m * p * r;
  const w = $("warn"); w.replaceChildren();
  const s = document.createElement("strong"); s.textContent = "This calls real models and costs money. ";
  w.append(s, document.createTextNode(calls + " calls (" + m + " models \u00d7 " + p + " prompts \u00d7 " + r + " run(s)). Each call is a full agent turn and can use tools and several model requests."));
  const bad = calls > MAX_CALLS ? "Too many calls: the limit is " + MAX_CALLS + "." : p > MAX_PROMPTS ? "At most " + MAX_PROMPTS + " prompts." : "";
  if (bad) w.append(document.createTextNode(" " + bad));
  $("run").disabled = cmp.running || !$("ack").checked || calls === 0 || Boolean(bad);
}

function fillModels(listing) {
  cmp.models = listing.models;
  const box = $("models"); box.replaceChildren();
  for (const m of cmp.models) {
    const l = document.createElement("label"); if (!m.available) l.className = "na";
    const i = document.createElement("input"); i.type = "checkbox"; i.value = m.spec; i.disabled = !m.available;
    l.append(i, document.createTextNode(" " + m.label + (m.available ? "" : " (not available)")));
    box.append(l);
  }
}

async function onRun(e) {
  e.preventDefault();
  if (cmp.running) return;
  const specs = chosen(), prompts = promptLines(), runs = runsValue(), mode = $("mode").value, limit = parseInt($("conc").value, 10);
  const jobs = [];
  prompts.forEach((prompt, promptIndex) => { for (let run = 1; run <= runs; run++) for (const model of specs) jobs.push({ model, prompt, promptIndex, run }); });
  cmp.running = true; cmp.stop = false;
  for (const id of ["mode", "runs", "conc", "prompts", "ack"]) $(id).disabled = true;
  document.querySelectorAll("#models input").forEach((i) => { i.disabled = true; });
  $("stop").hidden = false; $("progress").hidden = false; $("progress").max = jobs.length; $("progress").value = 0;
  refresh();
  const started = Date.now();
  let done = 0, failed = 0;
  const say = () => { $("status").textContent = done + " of " + jobs.length + " calls done, " + failed + " failed."; };
  say();
  const results = await runAll(jobs, mode, limit, (r) => { done++; if (!r.ok) failed++; $("progress").value = done; say(); });
  cmp.last = { started, finished: Date.now(), mode, models: specs, prompts, runs, stopped: cmp.stop, results };
  cmp.running = false;
  for (const id of ["mode", "runs", "conc", "prompts", "ack"]) $(id).disabled = false;
  document.querySelectorAll("#models input").forEach((i) => { i.disabled = !info(i.value).available; });
  $("stop").hidden = true; $("progress").hidden = true;
  $("status").textContent = "Done: " + done + " calls, " + failed + " failed.";
  showResults(cmp.last); refresh();
  $("h-results").scrollIntoView();
}

async function start() {
  $("prompts").value = EXAMPLES;
  net.status = (t) => { $("status").textContent = t; };
  await net.loadConfig();
  try { if (auth.enabled) await auth.finishLogin(); } catch (err) { $("status").textContent = err.message; }
  if (auth.enabled) {
    $("auth-box").hidden = false;
    const showAuth = () => {
      $("auth-state").textContent = auth.token() ? "Signed in" : "Not signed in";
      $("auth-button").textContent = auth.token() ? "Sign out" : "Sign in";
    };
    showAuth();
    // For an expired token. Cognito's callback URL is the chat page, so sign-in returns there.
    $("auth-button").addEventListener("click", () => {
      (auth.token() ? auth.logout() : auth.login()).catch((e) => { $("status").textContent = e.message; });
    });
  }
  for (const id of ["runs", "prompts", "ack"]) $(id).addEventListener("input", refresh);
  $("models").addEventListener("change", refresh);
  $("cmp-form").addEventListener("submit", onRun);
  $("stop").addEventListener("click", () => { cmp.stop = true; $("status").textContent = "Stopping after the running calls\u2026"; });
  $("dl-json").addEventListener("click", () => cmp.last && download("compare-" + stamp() + ".json", "application/json", JSON.stringify(cmp.last, null, 2)));
  $("dl-csv").addEventListener("click", () => cmp.last && download("compare-" + stamp() + ".csv", "text/csv", toCsv(cmp.last)));
  refresh();
  try {
    fillModels(await callOnce({ action: "models" }));
  } catch (err) {
    $("models").textContent = "Could not load the model list: " + (err.message || err);
  }
  refresh();
}

start();
