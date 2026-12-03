/* Rendering a turn trace.
   Shared by the inspector panel in the chat page and the standalone page, so
   both always show the same thing. */

const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const pretty = (v) => {
  try { return JSON.stringify(v, null, 2); } catch { return String(v); }
};

/* The point of the inspector: what the app sent versus what the gateway
   passed on. A policy that rewrites a request (masking a card number, adding
   a system prompt) is invisible in the chat window and obvious here. */
function diffMessages(sent, seen) {
  if (!Array.isArray(sent) || !Array.isArray(seen)) return null;
  const rows = [];
  const n = Math.max(sent.length, seen.length);
  for (let i = 0; i < n; i++) {
    const a = sent[i], b = seen[i];
    const at = a ? `${a.role}: ${typeof a.content === "string" ? a.content : pretty(a.content)}` : "—";
    const bt = b ? `${b.role}: ${typeof b.content === "string" ? b.content : pretty(b.content)}` : "—";
    if (at !== bt) rows.push({ i, at, bt });
  }
  return rows;
}

function section(title, inner) {
  return `<div class="sec"><h3>${esc(title)}</h3>${inner}</div>`;
}

function kv(pairs) {
  const rows = pairs
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`)
    .join("");
  return `<dl class="kv">${rows}</dl>`;
}

function renderTools(calls) {
  if (!calls || !calls.length) return "";
  const items = calls.map((c) => `
    <div class="tool">
      <div><span class="name">${esc(c.tool)}</span><span class="srv">${esc(c.server || "?")}</span>
        <span class="ms" style="float:right">${c.ms != null ? esc(c.ms) + " ms" : ""}</span></div>
      ${c.arguments ? `<pre class="code">${esc(pretty(c.arguments))}</pre>` : ""}
      ${c.error ? `<div style="color:var(--danger);margin-top:5px">${esc(c.error)}</div>` : ""}
      ${c.result_preview ? `<pre class="code">${esc(c.result_preview)}</pre>` : ""}
    </div>`).join("");
  return section(`Tool calls (${calls.length})`, items);
}

function renderSteps(steps) {
  if (!steps || !steps.length) return "";
  return steps.map((s, i) => {
    const bits = [];
    bits.push(kv([
      ["proxy", s.url],
      ["status", s.status],
      ["latency", s.ms != null ? s.ms + " ms" : null],
      ["tools offered", s.tool_count],
      ["finish", s.finish_reason],
      ["tokens", s.usage ? `${s.usage.prompt_tokens || "?"} in / ${s.usage.completion_tokens || "?"} out` : null],
    ]));

    if (s.response_headers && Object.keys(s.response_headers).length) {
      bits.push(`<pre class="code">${esc(pretty(s.response_headers))}</pre>`);
    }
    if (s.request) {
      bits.push(`<details><summary style="cursor:pointer;font-size:12px;color:var(--muted);margin:6px 0 4px">request body</summary><pre class="code">${esc(pretty(s.request))}</pre></details>`);
    }
    if (s.kind === "policy") {
      bits.push(`<div style="margin-top:6px"><span class="pill off">refused by a policy</span></div>`);
    } else if (s.kind === "rate_limited") {
      bits.push(`<div style="margin-top:6px"><span class="pill off">rate limited</span></div>`);
    } else if (s.kind === "infrastructure" || s.error) {
      bits.push(`<div style="margin-top:6px;color:var(--danger);font-size:12.5px">
        <strong>Not a guardrail.</strong> ${esc(s.error || "the call did not reach the model")}</div>`);
    }
    if (s.response) {
      bits.push(`<details${s.blocked ? " open" : ""}><summary style="cursor:pointer;font-size:12px;color:var(--muted);margin:6px 0 4px">response body</summary><pre class="code">${esc(pretty(s.response))}</pre></details>`);
    }
    return section(`LLM call ${i + 1}`, bits.join(""));
  }).join("");
}

function renderTrace(t, openFirst) {
  const outcome = t.outcome || (t.blocked ? "blocked" : "answered");
  const guard = t.guardrails
    ? `<span class="pill on">guardrails on</span>`
    : `<span class="pill off">guardrails off</span>`;

  const head = `
    <summary>
      <span class="ttl">${esc(t.user_message || "")}</span>
      ${guard}
      <span class="badge ${esc(outcome)}">${esc(outcome)}</span>
      <span class="ms">${t.ms != null ? esc(t.ms) + " ms" : ""}</span>
    </summary>`;

  const overview = section("Turn", kv([
    ["outcome", outcome],
    ["guardrails", t.guardrails ? "on" : "off"],
    ["proxy", t.llm_base],
    ["total", t.ms != null ? t.ms + " ms" : null],
    ["tools available", (t.tools_available || []).length],
    ["tool error", t.tool_error],
  ]));

  /* An unreachable MCP server is invisible in the chat window — the model
     just answers without tools and sounds vaguer than usual. Say it plainly. */
  const mcpErr = t.mcp_errors && Object.keys(t.mcp_errors).length
    ? section("MCP servers unreachable", Object.entries(t.mcp_errors).map(([k, v]) =>
        `<div class="tool"><span class="name">${esc(k)}</span>
           <div style="color:var(--danger);margin-top:4px">${esc(v)}</div></div>`).join(""))
    : "";

  const diff = diffMessages(t.request_sent, t.request_seen);
  const diffHtml = diff && diff.length
    ? section("Rewritten by a policy", diff.map((d) => `
        <div style="font-size:12px;margin-bottom:6px">
          <div style="color:var(--muted)">as the app sent it</div>
          <pre class="code">${esc(d.at)}</pre>
          <div style="color:var(--muted);margin-top:4px">as the provider received it</div>
          <pre class="code">${esc(d.bt)}</pre>
        </div>`).join(""))
    : "";

  return `<details class="trace"${openFirst ? " open" : ""}>
    ${head}${overview}${mcpErr}${diffHtml}${renderSteps(t.steps)}${renderTools(t.tool_calls)}
  </details>`;
}

function renderTraces(container, traces) {
  if (!traces || !traces.length) {
    container.innerHTML = `<div class="empty">Send a message to see what the gateway did with it.</div>`;
    return;
  }
  container.innerHTML = traces
    .slice()
    .reverse()
    .map((t, i) => renderTrace(t, i === 0))
    .join("");
}

window.Inspector = { renderTrace, renderTraces, esc, pretty };
