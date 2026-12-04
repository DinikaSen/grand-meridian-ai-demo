/* Rendering turn traces for the presenter views.
   One compact card per turn, readable from the back of a room: what was
   asked, whether the gateway let it through, which tools ran, what it cost.
   The raw request and response are still there, folded away, for the
   question that needs them. */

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

/* The last path segment of a proxy URL is its handle — the name a presenter
   recognises from the AI Workspace. */
const proxyName = (url) => {
  try { return new URL(url).pathname.split("/").filter(Boolean).pop() || url; }
  catch { return url || "?"; }
};

function totalsOf(t) {
  const steps = t.steps || [];
  const sum = (k) => steps.reduce((a, s) => a + ((s.usage || {})[k] || 0), 0);
  return {
    prompt: sum("prompt_tokens"),
    completion: sum("completion_tokens"),
    calls: steps.filter((s) => s.status === 200).length,
  };
}

/* What the gateway said when it refused. Policies answer in different
   shapes, so pull out the human-readable part where there is one. */
function refusalText(step) {
  const r = step.response;
  if (!r) return step.error || "";
  if (typeof r === "string") return r;
  const msg = r.message || (r.error && (r.error.message || r.error)) || r.description || r.raw;
  if (typeof msg === "string") return msg;
  return pretty(r);
}

function refusalBlock(t) {
  const step = (t.steps || []).find((s) => s.kind);
  if (!step) return "";
  const tot = totalsOf(t);
  const never = tot.calls === 0
    ? `<div class="note">Never reached the model — 0 tokens billed.</div>` : "";

  if (step.kind === "infrastructure") {
    return `<div class="tsec">
      <div class="row">${pill("not a guardrail", "block")}
        <span class="cap">the call failed before any policy decision · HTTP ${esc(step.status ?? "?")}</span></div>
      <div class="mono-box">${esc(step.error || refusalText(step))}</div>
    </div>`;
  }
  const label = step.kind === "rate_limited" ? "rate limited" : "policy violation";
  return `<div class="tsec">
    <div class="row">${pill(label, "block")}
      <span class="cap">rejected at the gateway · HTTP ${esc(step.status ?? "?")}</span></div>
    <div class="mono-box">${esc(refusalText(step))}</div>
    ${never}
  </div>`;
}

function toolsBlock(t) {
  const calls = t.tool_calls || [];
  if (!calls.length) return "";
  const tot = totalsOf(t);
  const lines = calls.map((c) => {
    const failed = c.error || c.is_error;
    const size = c.chars != null ? c.chars : (c.result_preview || "").length;
    return `<div><span class="srv">${esc(c.server || "mcp")}</span>
      <strong class="${failed ? "bad" : ""}">${esc(c.tool)}</strong>(${esc(truncate(JSON.stringify(c.arguments || {}), 110))})
      <span class="${failed ? "bad" : "dim"}">→ ${failed ? "FAILED" : size.toLocaleString() + " chars"} · ${esc(c.ms)} ms</span></div>`;
  }).join("");
  return `<div class="tsec">
    <div class="row">${pill("MCP tools", "info")}
      <span class="cap">${calls.length} call${calls.length > 1 ? "s" : ""} · ${tot.calls} LLM round trip${tot.calls === 1 ? "" : "s"}</span></div>
    <div class="mono-box">${lines}</div>
  </div>`;
}

function mcpErrorBlock(t) {
  const errs = t.mcp_errors || {};
  const names = Object.keys(errs);
  if (!names.length) return "";
  /* An unreachable MCP server is invisible in the chat — the model just
     answers without tools and sounds vaguer than usual. Say it plainly. */
  return `<div class="tsec">
    <div class="row">${pill("MCP unreachable", "warn")}
      <span class="cap">${esc(names.join(", "))} — the model answered without these tools</span></div>
    <div class="mono-box">${names.map((n) => `<strong>${esc(n)}</strong> ${esc(errs[n])}`).join("<br>")}</div>
  </div>`;
}

function rawBlock(t) {
  const steps = t.steps || [];
  if (!steps.length) return "";
  const parts = steps.map((s, i) => `
    <div class="raw-h">LLM call ${i + 1} · HTTP ${esc(s.status ?? "—")} · ${esc(s.ms ?? "?")} ms</div>
    <pre class="code">${esc(pretty({ url: s.url, headers: s.response_headers, request: s.request, response: s.response }))}</pre>`).join("");
  return `<details class="raw"><summary>raw request and response</summary>${parts}</details>`;
}

function renderTurn(t, index) {
  const outcome = t.outcome || (t.blocked ? "blocked" : "answered");
  const refused = outcome === "blocked" || outcome === "rate_limited";
  const broken = outcome === "error";
  const tot = totalsOf(t);
  const tone = refused || broken ? "block" : "";

  const verdict = refused ? pill(outcome.replace("_", " "), "block-solid")
    : broken ? pill("error", "block-solid")
    : pill("allowed", "ok");

  const guard = t.guardrails ? pill("guardrails on", "ok") : pill("guardrails off", "block");

  return `<article class="turn ${refused || broken ? "refused" : ""}">
    <div class="thead">
      <span class="tno">turn ${index + 1}</span>
      <span class="tmsg">${esc(truncate(t.user_message || "", 64))}</span>
      <span class="tright">${verdict}</span>
    </div>
    <div class="tsec slim">
      <div class="row">${guard}
        <span class="cap">via <span class="mono">${esc(proxyName(t.llm_base))}</span></span></div>
    </div>
    ${refusalBlock(t)}${mcpErrorBlock(t)}${toolsBlock(t)}
    <div class="stats">
      ${stat(tot.prompt.toLocaleString(), "prompt", tone)}
      ${stat(tot.completion.toLocaleString(), "completion", tone)}
      ${stat(String(tot.calls), "llm calls", "")}
      ${stat(((t.ms || 0) / 1000).toFixed(1) + "s", "elapsed", "")}
    </div>
    ${rawBlock(t)}
  </article>`;
}

function renderTraces(container, traces) {
  if (!traces || !traces.length) {
    container.innerHTML = `<div class="empty">Send a message to see what the gateway did with it.</div>`;
    return;
  }
  /* Keep any open "raw" sections open across refreshes. */
  const open = new Set(
    [...container.querySelectorAll("article.turn")].flatMap((a, i) =>
      a.querySelector("details.raw[open]") ? [i] : [])
  );

  const sum = traces.reduce((a, t) => {
    const x = totalsOf(t);
    return {
      p: a.p + x.prompt, c: a.c + x.completion,
      b: a.b + (t.outcome === "blocked" || t.outcome === "rate_limited" ? 1 : 0),
    };
  }, { p: 0, c: 0, b: 0 });

  container.innerHTML =
    traces.map(renderTurn).join("") +
    `<div class="session-total">session total: <strong>${sum.p.toLocaleString()}</strong> prompt ·
       <strong>${sum.c.toLocaleString()}</strong> completion · <strong>${sum.b}</strong> blocked</div>`;

  container.querySelectorAll("article.turn").forEach((a, i) => {
    if (open.has(i)) a.querySelector("details.raw")?.setAttribute("open", "");
  });
  requestAnimationFrame(() => (container.scrollTop = container.scrollHeight));
}

window.Inspector = { renderTraces, esc, pretty };
