/* Agent activity for the presenter view, laid out like a browser's network
   panel. One table per turn; one row per call, in the order the calls
   started, with a waterfall showing when each ran. A call made inside another
   is indented under it. Click a row for the exchange itself:

     Headers   URL, method, status, request and response headers
     Payload   the request body
     Response  the response body
     Token     the claims of the access token the caller presented

   Every value is what the web app or an agent recorded at its own HTTP client.
   Credentials in headers arrive already masked; nothing is made up here. */

const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const pretty = (v) => {
  try { return JSON.stringify(v, null, 2); } catch { return String(v); }
};

/* JSON with light colouring. Works on the escaped text, so it is safe to
   insert as HTML. */
function colour(value) {
  if (value == null) return `<span class="nx-none">(empty)</span>`;
  if (typeof value === "string") return esc(value);
  return esc(pretty(value)).replace(
    /(&quot;(?:\\.|(?!&quot;)[^\\])*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g,
    (m, str, colon, word, num) => {
      if (str) return colon ? `<span class="j-k">${str}</span>:` : `<span class="j-s">${str}</span>`;
      if (word) return `<span class="j-b">${word}</span>`;
      return `<span class="j-n">${num}</span>`;
    });
}

/* A body, shown whole but with its long lists folded: each item of a list of
   objects (the tool definitions and the messages of an LLM request, the
   artifacts of an A2A task) is one line that opens on click. Nothing is left
   out; the last two messages start open because they are what changed. */
function body(value) {
  if (value == null || typeof value !== "object" || Array.isArray(value)) return `<pre class="nx-json">${colour(value)}</pre>`;
  const indent = (html) => html.replace(/\n/g, "\n  ");
  const label = (item) => {
    const f = item.function || item;
    const name = f.name || item.role || item.type || "";
    const text = typeof item.content === "string" ? item.content : item.tool_calls ? "→ " + item.tool_calls.map((c) => (c.function || {}).name).join(", ") : f.description || "";
    return `<span class="j-s">${esc(name)}</span> <span class="nx-none">${esc(truncate(String(text).replace(/\s+/g, " "), 90))}</span>`;
  };
  /* A value as JSON text: a string keeps its quotes, null reads as null. */
  const json = (v) =>
    typeof v === "string" ? `<span class="j-s">${esc(JSON.stringify(v))}</span>`
    : v === null ? `<span class="j-b">null</span>` : colour(v);
  const entries = Object.entries(value);
  const parts = entries.map(([k, v], n) => {
    const comma = n < entries.length - 1 ? "," : "";
    const key = `<span class="j-k">&quot;${esc(k)}&quot;</span>: `;
    const foldable = Array.isArray(v) && v.length > 2 && v.every((x) => x && typeof x === "object");
    if (!foldable) return `<pre class="nx-json">  ${key}${indent(json(v))}${comma}</pre>`;
    const items = v.map((item, i) => {
      const open = k === "messages" && i >= v.length - 2 ? " open" : "";
      return `<details class="nx-fold"${open}><summary><span class="nx-none">${i}</span> ${label(item)}</summary><pre class="nx-json">${colour(item)}</pre></details>`;
    }).join("");
    return `<pre class="nx-json">  ${key}[ <span class="nx-none">${v.length} items — click one to open</span></pre>${items}<pre class="nx-json">  ]${comma}</pre>`;
  });
  return `<pre class="nx-json">{</pre>${parts.join("")}<pre class="nx-json">}</pre>`;
}

/* Numbers that crossed an A2A hop arrive as floats (200.0); show them whole. */
const whole = (n) => (typeof n === "number" ? Math.round(n) : n);
const dur = (ms) => (ms == null ? "" : ms >= 1000 ? (ms / 1000).toFixed(2) + " s" : whole(ms) + " ms");
const truncate = (s, n) => (s.length > n ? s.slice(0, n) + "…" : s);

/* Every event in a turn, parents before their children. */
function flatten(events, depth = 0, out = []) {
  (events || []).forEach((e) => {
    out.push({ e, depth });
    flatten(e.children, depth + 1, out);
  });
  return out;
}

const statusOf = (e) => whole((e.wire && e.wire.status) ?? e.http_status);
const failed = (e) => e.status === "denied" || e.status === "blocked" || e.status === "error";

/* What the call was, and a few words about it. */
function naming(e) {
  const d = e.detail || {};
  if (e.kind === "llm") {
    const asked = Array.isArray(d.model_asked_for)
      ? "→ wants " + d.model_asked_for.join(", ")
      : d.guardrail ? "stopped by " + d.guardrail
      : e.status === "ok" ? "→ reply" : "";
    return ["chat/completions", asked];
  }
  if (e.kind === "mcp") return [e.title, "tools/call"];
  if (e.kind === "a2a") return [e.title, d.task_state ? "task " + d.task_state.replace("TASK_STATE_", "").toLowerCase() : ""];
  if (e.kind === "http" && e.wire) {
    try { return [new URL(e.wire.url).pathname, ""]; } catch { /* fall through */ }
  }
  return [e.title, ""];
}

/* ---------- the detail tabs ---------- */

const kv = (pairs) =>
  `<div class="nx-kv">${pairs.map(([k, v, raw]) => `<div class="k">${esc(k)}:</div><div class="v">${raw ? v : esc(v)}</div>`).join("")}</div>`;

const headerPairs = (h) => Object.entries(h || {}).map(([k, v]) =>
  [k, /\(masked\)/.test(v) ? `<span class="masked">${esc(v)}</span>` : esc(v), true]);

function headersTab(e) {
  const w = e.wire;
  if (!w) {
    const d = e.detail || {};
    return `<div class="nx-note">No HTTP exchange was recorded for this call.</div>` +
      kv([["Caller", e.actor], ["Called", e.target], ["Operation", e.title], ["Outcome", e.status],
          ...(d.endpoint ? [["Endpoint", d.endpoint]] : []), ...(d.error ? [["Error", d.error]] : [])]);
  }
  const ok = w.status < 400;
  return `<div class="nx-sec">General</div>` +
    kv([["Request URL", w.url], ["Request Method", w.method],
        ["Status Code", `<span class="dot ${ok ? "" : "bad"}"></span>${esc(w.status)} ${esc(w.reason || "")}`, true],
        ["Caller", e.actor], ["Duration", dur(e.ms)]]) +
    `<div class="nx-sec">Request headers</div>${kv(headerPairs(w.request_headers))}` +
    `<div class="nx-sec">Response headers</div>${kv(headerPairs(w.response_headers))}`;
}

function bodyTab(e, which) {
  const w = e.wire;
  if (!w) return `<div class="nx-note">No HTTP exchange was recorded for this call.</div>`;
  /* An LLM request is recorded as its last message only; say what was left out. */
  const cut = w.redacted;
  const count = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const notes = which === "request" && cut
    ? `<div class="nx-note"><span class="nx-redacted">redacted</span> Only the last message is shown. Not shown: ${esc(count(cut.earlier_messages, "earlier message"))} and ${esc(count(cut.tool_definitions, "tool definition"))} sent with it.</div>`
    : "";
  const title = which === "request" ? "Request body" : `Response body · ${esc(w.status)} ${esc(w.reason || "")}`;
  return `${notes}<div class="nx-sec">${title}</div>${body(w[which + "_body"])}`;
}

function tokenTab(e) {
  const claims = ((e.detail || {}).identity || {}).claims;
  if (!claims || !Object.keys(claims).length) {
    return `<div class="nx-note">${e.kind === "llm"
      ? "No access token on this call. The model is reached with the gateway key Agent Manager issued to this agent for this LLM provider; it is sent in the API-Key header."
      : "No access token was recorded for this call."}</div>`;
  }
  const when = (v) => (typeof v === "number" ? `${whole(v)}  (${new Date(v * 1000).toISOString().replace(".000Z", "Z")})` : v);
  const pairs = Object.entries(claims).map(([k, v]) => {
    if (k === "scope") {
      const scopes = String(v || "").split(/\s+/).filter(Boolean);
      return [k, scopes.length ? scopes.map((s) => `<span class="scope">${esc(s)}</span>`).join(" ") : "(none)", true];
    }
    if (k === "exp" || k === "iat" || k === "nbf") return [k, when(v)];
    return [k, typeof v === "object" ? JSON.stringify(v) : v];
  });
  const refused = e.status === "denied"
    ? `<div class="nx-note bad">The gateway refused this call with these scopes: none of them covers ${esc(e.title)}.</div>` : "";
  return `<div class="nx-note">Claims decoded from the access token ${esc(e.actor)} sent in the Authorization header. The token itself is not kept.</div>${refused}${kv(pairs)}`;
}

const TABS = [["headers", "Headers"], ["payload", "Payload"], ["response", "Response"], ["token", "Token"]];

function detail(e, tab) {
  const pane = tab === "payload" ? bodyTab(e, "request") : tab === "response" ? bodyTab(e, "response") : tab === "token" ? tokenTab(e) : headersTab(e);
  return `<div class="nx-detail">
    <div class="nx-tabs">${TABS.map(([id, label]) => `<button class="${id === tab ? "on" : ""}" data-tab="${id}">${label}</button>`).join("")}</div>
    <div class="nx-pane">${pane}</div>
  </div>`;
}

/* ---------- a turn ---------- */

/* The sentence a presenter would say about the turn. */
function headline(all) {
  const denied = all.find((x) => x.e.kind === "mcp" && x.e.status === "denied");
  const handed = all.find((x) => x.e.kind === "a2a");
  const blocked = all.find((x) => x.e.status === "blocked");
  const code = (x) => (statusOf(x.e) ? ` (${statusOf(x.e)})` : "");
  if (blocked) {
    return { tone: "bad", html: `A guardrail (<strong>${esc(blocked.e.detail?.guardrail || "policy")}</strong>) stopped the request at the gateway${esc(code(blocked))} before it reached the model.` };
  }
  if (denied && handed) {
    const ok = handed.e.status === "ok";
    return { tone: ok ? "" : "warn", html: `${esc(denied.e.actor)} was refused <strong>${esc(denied.e.title)}</strong>${esc(code(denied))}, then handed the booking to the ${esc(handed.e.target)} over A2A${ok ? ", which made it." : ", which did not complete it."}` };
  }
  if (denied) return { tone: "warn", html: `${esc(denied.e.actor)} was refused <strong>${esc(denied.e.title)}</strong>${esc(code(denied))}: its role does not cover that tool.` };
  return null;
}

const LABEL = { answered: "answered", blocked: "blocked", handed_over: "handed over", denied: "refused", error: "error" };

/* Which rows are open and on which tab, and which turns are collapsed. Kept
   here so a refresh of the list does not close what the presenter opened. */
const openRows = new Map(); /* "<trace id>:<row>" -> tab */
const collapsed = new Set(); /* trace ids */
const seen = new Set(); /* trace ids already shown once */

function renderTurn(t, index) {
  const all = flatten(t.events);
  const outcome = t.outcome || "answered";

  /* First sight of a turn: open the call that was refused, on the tab that
     explains it, since that is what the turn is about. */
  if (!seen.has(t.id)) {
    seen.add(t.id);
    const i = all.findIndex((x) => x.e.status === "denied" || x.e.status === "blocked");
    if (i >= 0) openRows.set(`${t.id}:${i}`, all[i].e.status === "denied" ? "token" : "response");
  }
  const shut = collapsed.has(t.id);

  /* Waterfall: positions relative to the earliest start in the turn. The web
     app and the agents run on different machines, so their clocks may differ
     slightly; bars are clamped to the track. */
  const starts = all.filter((x) => x.e.at != null).map((x) => x.e.at);
  const t0 = starts.length ? Math.min(...starts) : 0;
  const span = Math.max(t.ms || 0, ...all.map((x) => (x.e.at != null ? x.e.at - t0 + (x.e.ms || 0) : 0)), 1);
  const bar = (e) => {
    if (e.at == null) return "";
    const left = Math.min(Math.max(((e.at - t0) / span) * 100, 0), 99);
    const width = Math.min(Math.max(((e.ms || 0) / span) * 100, 0.6), 100 - left);
    return `<i class="${esc(e.kind)} ${failed(e) ? "bad" : ""}" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%"></i>`;
  };

  const rows = all.map(({ e, depth }, i) => {
    const key = `${t.id}:${i}`;
    const tab = openRows.get(key);
    const bad = failed(e);
    const [op, sub] = naming(e);
    const st = statusOf(e);
    return `<div class="nx-row ${bad ? "bad" : ""} ${tab ? "sel" : ""}">
      <div class="line" data-row="${esc(key)}">
        <span class="nx-no">${i + 1}</span>
        <span class="nx-type t-${esc(e.kind)}">${esc(String(e.kind).toUpperCase())}</span>
        <span class="nx-name" style="--depth:${depth}">
          <div class="op">${esc(op)} <span class="m">${esc(truncate(sub, 60))}</span></div>
          <div class="who">${esc(e.actor)} → ${esc(e.target)}</div>
        </span>
        <span class="nx-st ${bad ? "bad" : "ok"}">${esc(st ?? (bad ? "failed" : "ok"))}${bad && st ? " ✕" : ""}</span>
        <span class="nx-ms">${esc(dur(e.ms))}</span>
        <span class="nx-wf">${bar(e)}</span>
      </div>
      ${tab ? detail(e, tab) : ""}
    </div>`;
  }).join("");

  const llm = all.filter((x) => x.e.kind === "llm");
  const sum = (k) => llm.reduce((a, x) => a + ((x.e.detail || {})[k] || 0), 0);
  const refused = all.filter((x) => x.e.status === "denied" || x.e.status === "blocked").length;
  const line = headline(all);

  return `<article class="nx" data-turn="${esc(t.id)}">
    <div class="nx-turn" data-toggle="${esc(t.id)}">
      <span class="n">turn ${index + 1}</span>
      <span class="q">${esc(truncate(t.user_message || "", 90))}</span>
      <span class="tag ${esc(outcome)}">${esc(LABEL[outcome] || outcome)}</span>
      ${t.guardrails ? "" : `<span class="tag off">guardrails off</span>`}
      <span class="r">${all.length} call${all.length === 1 ? "" : "s"} · ${((t.ms || 0) / 1000).toFixed(1)} s ${shut ? "▸" : "▾"}</span>
    </div>
    ${shut ? "" : `
    ${line ? `<div class="nx-say ${line.tone}">${line.html}</div>` : ""}
    <div class="nx-cols"><span>#</span><span>Type</span><span>Name</span><span>Status</span><span class="r">Time</span><span>Waterfall</span></div>
    ${rows}
    <div class="nx-foot">
      <span><b>${all.length}</b> requests</span>
      <span><b>${all.filter((x) => x.e.kind === "mcp").length}</b> tool calls</span>
      <span><b>${llm.length}</b> LLM calls</span>
      <span><b>${whole(sum("prompt_tokens") + sum("completion_tokens")).toLocaleString()}</b> tokens</span>
      ${refused ? `<span class="bad"><b>${refused}</b> refused</span>` : ""}
      <span class="end">finish <b>${((t.ms || 0) / 1000).toFixed(2)} s</b></span>
    </div>`}
  </article>`;
}

let lastTraces = [];
let lastContainer = null;

function paint(toEnd) {
  const c = lastContainer;
  if (!c) return;
  const top = c.scrollTop;
  /* Scroll positions inside open panes survive a repaint. */
  const keyOf = (r) => r.querySelector(".line").dataset.row;
  const panes = new Map([...c.querySelectorAll(".nx-row.sel")].map((r) => [keyOf(r), r.querySelector(".nx-pane")?.scrollTop || 0]));
  c.innerHTML = lastTraces.map(renderTurn).join("");
  c.querySelectorAll(".nx-row.sel").forEach((r) => {
    const pane = r.querySelector(".nx-pane");
    if (pane) pane.scrollTop = panes.get(keyOf(r)) || 0;
  });
  if (toEnd) requestAnimationFrame(() => (c.scrollTop = c.scrollHeight));
  else c.scrollTop = top;
}

function onClick(ev) {
  const tab = ev.target.closest("[data-tab]");
  const line = ev.target.closest("[data-row]");
  const turn = ev.target.closest("[data-toggle]");
  if (tab) {
    openRows.set(tab.closest(".nx-row").querySelector(".line").dataset.row, tab.dataset.tab);
  } else if (line) {
    const key = line.dataset.row;
    if (openRows.has(key)) openRows.delete(key); else openRows.set(key, "headers");
  } else if (turn) {
    const id = turn.dataset.toggle;
    if (collapsed.has(id)) collapsed.delete(id); else collapsed.add(id);
  } else return;
  paint(false);
}

function renderTraces(container, traces) {
  if (lastContainer !== container) {
    container.addEventListener("click", onClick);
    lastContainer = container;
  }
  if (!traces || !traces.length) {
    lastTraces = [];
    openRows.clear(); collapsed.clear(); seen.clear();
    container.innerHTML = `<div class="empty">Send a message to see the calls behind the answer.</div>`;
    return;
  }
  const lastId = (list) => (list.length ? list[list.length - 1].id : null);
  const grew = traces.length !== lastTraces.length || lastId(traces) !== lastId(lastTraces);
  /* A new turn: fold the earlier ones away so the new one has the room. */
  if (grew) traces.slice(0, -1).forEach((t) => collapsed.add(t.id));
  lastTraces = traces;
  paint(grew);
}

window.Inspector = { renderTraces, esc, pretty };
