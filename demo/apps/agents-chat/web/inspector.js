/* Rendering agent activity for the presenter view.
   One card per turn. Inside it, one row per call, in the order they happened,
   the way a browser's network panel lists requests: who called what, how it
   ended, how long it took. A call made inside another call is indented under
   it. Click a row for its details: arguments, the identity on the token and
   its scopes, the result. Everything shown was reported by the app or the
   agents themselves; nothing is reconstructed here. */

const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const pretty = (v) => {
  try { return JSON.stringify(v, null, 2); } catch { return String(v); }
};

const pill = (text, tone) => `<span class="ipill ${tone || "mute"}">${esc(text)}</span>`;

const stat = (value, label, tone) =>
  `<div><div class="stat-v ${tone || ""}">${esc(value)}</div><div class="stat-l">${esc(label)}</div></div>`;

const truncate = (s, n) => (s.length > n ? s.slice(0, n) + "…" : s);

const KIND = { token: "TOKEN", http: "HTTP", llm: "LLM", mcp: "MCP", a2a: "A2A" };

/* Numbers that crossed an A2A hop arrive as floats (200.0); show them whole. */
const whole = (n) => (typeof n === "number" ? Math.round(n) : n);

/* Every event in a turn, parents before their children. */
function flatten(events, depth = 0, out = []) {
  (events || []).forEach((e) => {
    out.push({ e, depth });
    flatten(e.children, depth + 1, out);
  });
  return out;
}

function verdict(e) {
  const code = e.http_status != null ? " " + whole(e.http_status) : "";
  if (e.status === "denied") return `<span class="net-st bad">refused${esc(code)}</span>`;
  if (e.status === "blocked") return `<span class="net-st bad">guardrail${esc(code)}</span>`;
  if (e.status === "error") return `<span class="net-st warn">failed${esc(code)}</span>`;
  return `<span class="net-st ok">${esc(code.trim() || "ok")}</span>`;
}

/* The one line that says what the call was. */
function summary(e) {
  const d = e.detail || {};
  if (e.kind === "mcp") {
    return `<strong>${esc(e.title)}</strong><span class="dim">(${esc(truncate(JSON.stringify(d.arguments || {}), 70))})</span>`;
  }
  if (e.kind === "llm") {
    const asked = Array.isArray(d.model_asked_for) ? "→ wants " + d.model_asked_for.join(", ") : (d.guardrail ? "stopped by " + d.guardrail : "→ reply");
    return `<strong>${esc(e.title)}</strong> <span class="dim">${esc(asked)}</span>`;
  }
  if (e.kind === "a2a") {
    return `<strong>${esc(e.title)}</strong> <span class="dim">${esc(d.task_state ? d.task_state.replace("TASK_STATE_", "").toLowerCase() : "")}</span>`;
  }
  return `<strong>${esc(e.title)}</strong>`;
}

/* What to show when a row is opened, most useful first. */
function detailRows(e) {
  const d = e.detail || {};
  const rows = [];
  const add = (k, v) => { if (v != null && v !== "" && !(Array.isArray(v) && !v.length)) rows.push([k, v]); };
  if (d.identity && Object.keys(d.identity).length) {
    add("called as", d.identity.client);
    add("token audience", Array.isArray(d.identity.audience) ? d.identity.audience.join(", ") : d.identity.audience);
    add("token scopes", (d.identity.scopes || []).join("  ") || "none");
  }
  add("endpoint", d.endpoint);
  add("reason", d.reason);
  add("guardrail", d.guardrail);
  add("assessment", d.assessment);
  if (e.kind === "llm" && d.reached_the_model === false) add("reached the model", "no — 0 tokens billed");
  add("request", d.request);
  if (d.arguments && Object.keys(d.arguments).length) add("arguments", pretty(d.arguments));
  add("task", d.task_id);
  add("task state", d.task_state);
  if (d.prompt_tokens != null) add("tokens", `${whole(d.prompt_tokens)} prompt · ${whole(d.completion_tokens ?? 0)} completion`);
  add("result", d.result);
  add("reply", d.reply);
  add("error", d.error);
  add("guardrails", d.guardrails);
  return rows.map(([k, v]) => `<div class="net-k">${esc(k)}</div><div class="net-v">${esc(v)}</div>`).join("");
}

function row({ e, depth }, i) {
  const tone = e.status === "denied" || e.status === "blocked" ? "bad" : e.status === "error" ? "warn" : "";
  return `<details class="net-row ${tone}" style="--depth:${depth}">
    <summary>
      <span class="net-no">${i + 1}</span>
      <span class="net-kind k-${esc(e.kind)}">${esc(KIND[e.kind] || e.kind)}</span>
      <span class="net-who">${esc(e.actor)} <span class="arrow">→</span> ${esc(e.target)}</span>
      <span class="net-what">${summary(e)}</span>
      ${verdict(e)}
      <span class="net-ms">${e.ms != null ? esc(whole(e.ms)) + " ms" : ""}</span>
    </summary>
    <div class="net-detail">${detailRows(e)}</div>
  </details>`;
}

/* The sentence a presenter would say about the turn. */
function headline(all) {
  const denied = all.find((x) => x.e.kind === "mcp" && x.e.status === "denied");
  const handed = all.find((x) => x.e.kind === "a2a");
  const blocked = all.find((x) => x.e.status === "blocked");
  if (blocked) {
    return { tone: "block", text: `A guardrail (${blocked.e.detail?.guardrail || "policy"}) stopped the request at the gateway before it reached the model.` };
  }
  if (denied && handed) {
    const ok = handed.e.status === "ok";
    return { tone: ok ? "info" : "warn", text: `${denied.e.actor} was refused ${denied.e.title} (its role does not cover it), then handed the booking to the ${handed.e.target} over A2A${ok ? ", which made it." : ", which did not complete it."}` };
  }
  if (denied) return { tone: "warn", text: `${denied.e.actor} was refused ${denied.e.title}: its role does not cover that tool.` };
  return null;
}

function renderTurn(t, index) {
  const all = flatten(t.events);
  const outcome = t.outcome || "answered";
  const refused = outcome === "blocked";
  const broken = outcome === "error";
  const llm = all.filter((x) => x.e.kind === "llm");
  const sum = (k) => llm.reduce((a, x) => a + ((x.e.detail || {})[k] || 0), 0);
  const label = { answered: "answered", blocked: "blocked", handed_over: "handed over", denied: "refused", error: "error" }[outcome] || outcome;
  const tone = refused || broken ? "block-solid" : outcome === "handed_over" ? "info" : outcome === "denied" ? "warn" : "ok";
  const line = headline(all);

  return `<article class="turn ${refused || broken ? "refused" : ""}">
    <div class="thead">
      <span class="tno">turn ${index + 1}</span>
      <span class="tmsg">${esc(truncate(t.user_message || "", 64))}</span>
      <span class="tright">${pill(label, tone)}</span>
    </div>
    <div class="tsec slim">
      <div class="row">${t.guardrails ? pill("guardrails on", "ok") : pill("guardrails off", "block")}
        <span class="cap">${all.length} call${all.length === 1 ? "" : "s"} · ${new Set(all.map((x) => x.e.actor)).size} parties</span></div>
      ${line ? `<div class="net-line ${line.tone}">${esc(line.text)}</div>` : ""}
    </div>
    <div class="net">${all.map(row).join("")}</div>
    <div class="stats">
      ${stat(String(all.filter((x) => x.e.kind === "mcp").length), "tool calls", "")}
      ${stat(String(llm.length), "llm calls", "")}
      ${stat((sum("prompt_tokens") + sum("completion_tokens")).toLocaleString(), "tokens", "")}
      ${stat(((t.ms || 0) / 1000).toFixed(1) + "s", "elapsed", "")}
    </div>
    <details class="raw"><summary>raw activity</summary><pre class="code">${esc(pretty(t.events))}</pre></details>
  </article>`;
}

function renderTraces(container, traces) {
  if (!traces || !traces.length) {
    container.innerHTML = `<div class="empty">Send a message to see the calls behind the answer.</div>`;
    return;
  }
  /* Keep opened rows open across refreshes. */
  const open = new Set([...container.querySelectorAll("details[open]")].map((d) => d.dataset.key));
  container.innerHTML = traces.map(renderTurn).join("");
  container.querySelectorAll("article.turn").forEach((a, ti) => {
    a.querySelectorAll("details").forEach((d, di) => {
      d.dataset.key = `${ti}.${di}`;
      if (open.has(d.dataset.key)) d.setAttribute("open", "");
    });
  });
  requestAnimationFrame(() => (container.scrollTop = container.scrollHeight));
}

window.Inspector = { renderTraces, esc, pretty };
