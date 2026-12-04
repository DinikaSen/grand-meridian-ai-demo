/* Presenter view: the guest's chat on the left, what the gateway did on the
   right. Everything in the right pane comes from /traces — only what the app
   actually observed. */

const params = new URLSearchParams(location.search);
/* ?session=<id> resumes a conversation started in the landing page's widget,
   so "Inspect at the gateway" opens on the turns already sent. */
const SESSION =
  params.get("session") ||
  (crypto.randomUUID ? crypto.randomUUID() : "d-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8));

const $ = (id) => document.getElementById(id);
const messages = $("messages");
const inspBody = $("inspBody");
const guardToggle = $("guardToggle");
const guardInput = $("guardInput");

let sending = false;

if (window.marked && marked.setOptions) marked.setOptions({ breaks: true, gfm: true });
/* Replies are model output: parse as markdown, sanitize, and fall back to
   escaped text if either library failed to load. */
const md = (s) =>
  window.marked && window.DOMPurify
    ? DOMPurify.sanitize(marked.parse(String(s)))
    : Inspector.esc(s).replace(/\n/g, "<br>");

/* ---------- guest pane ---------- */

function scrollDown() {
  requestAnimationFrame(() => (messages.scrollTop = messages.scrollHeight));
}

function bubbleUser(text) {
  const b = document.createElement("div");
  b.className = "bubble user";
  b.textContent = text;
  messages.appendChild(b);
  scrollDown();
}

function bubbleBot(text, outcome) {
  const refused = outcome === "blocked" || outcome === "error" || outcome === "rate_limited";
  const b = document.createElement("div");
  b.className = "bubble bot" + (refused ? " refused" : "");
  b.innerHTML = md(text);
  messages.appendChild(b);
  if (outcome) {
    const tag = document.createElement("span");
    tag.className = `badge ${outcome}`;
    tag.textContent = outcome.replace("_", " ");
    messages.appendChild(tag);
  }
  scrollDown();
}

function typing() {
  const t = document.createElement("div");
  t.className = "bubble bot";
  t.innerHTML = `<span class="cm-dot"></span><span class="cm-dot"></span><span class="cm-dot"></span>`;
  messages.appendChild(t);
  scrollDown();
  return t;
}

function divider(text) {
  const d = document.createElement("div");
  d.className = "divider";
  d.textContent = text;
  messages.appendChild(d);
  scrollDown();
}

/* ---------- inspector pane ---------- */

async function refreshInspector() {
  try {
    const { traces } = await (await fetch(`/traces?session_id=${encodeURIComponent(SESSION)}`)).json();
    Inspector.renderTraces(inspBody, traces);
    $("inspSummary").textContent = traces.length
      ? `${traces.length} turn${traces.length === 1 ? "" : "s"}`
      : "";
    return traces;
  } catch {
    return []; /* the chat still works without the panel */
  }
}

/* ---------- policies strip ---------- */

let POLICIES = null;

const polPill = (p, tone) =>
  `<span class="ipill ${tone}" title="${Inspector.esc(JSON.stringify(p.params || {}, null, 1))}">${Inspector.esc(p.name)}${p.version ? " " + Inspector.esc(p.version) : ""}</span>`;

function polList(entry) {
  if (!entry) return `<span class="ipill mute">not configured</span>`;
  if (entry.missing) return `<span class="who">${Inspector.esc(entry.context)}</span><span class="ipill warn">not found on the gateway</span>`;
  const pills = entry.policies.length
    ? entry.policies.map((p) => polPill(p, "ok")).join("")
    : `<span class="ipill mute">none</span>`;
  return `<span class="who">${Inspector.esc(entry.name || entry.context)}</span>${pills}`;
}

/* Shows the chain on whichever LLM proxy the toggle currently points at, so
   flipping the switch visibly changes the list. */
function renderPolicies() {
  const llm = $("polLlm"), mcp = $("polMcp"), note = $("polNote");
  if (!POLICIES) { llm.innerHTML = `<span class="ipill mute">loading…</span>`; return; }
  if (!POLICIES.ok) {
    /* Unreachable without access to the gateway controller. Say so; never
       fall back to a list kept in this app. */
    llm.innerHTML = `<span class="ipill warn">policy list unavailable</span>`;
    mcp.innerHTML = "";
    note.textContent = POLICIES.error || "";
    return;
  }
  const on = guardInput.checked;
  llm.innerHTML = polList(on ? POLICIES.llm.guarded : POLICIES.llm.unguarded);
  mcp.innerHTML = Object.values(POLICIES.mcp).map(polList).join(`<span class="sep"></span>`);
  note.textContent =
    "What is attached, not what fired: a policy that rewrites a request leaves no trace on a successful response. Hover a policy for its settings.";
}

async function loadPolicies() {
  try { POLICIES = await (await fetch("/api/policies")).json(); }
  catch { POLICIES = { ok: false, error: "could not load the policy list" }; }
  renderPolicies();
}

/* ---------- setup ---------- */

async function boot() {
  try {
    const cfg = await (await fetch("/config")).json();
    /* ?guardrails=on|off — set by the widget's "Inspect at the gateway" link,
       so this page opens with the switch where the guest left it. */
    const asked = params.get("guardrails");
    const start =
      cfg.toggle_available && (asked === "on" || asked === "off") ? asked === "on" : cfg.guardrails_default;
    guardInput.checked = start;
    guardToggle.dataset.on = String(start);

    if (!cfg.toggle_available) {
      /* Only one proxy is configured, so the switch would move and change
         nothing. Saying so beats demoing a toggle that does not toggle. */
      guardToggle.setAttribute("aria-disabled", "true");
      guardInput.disabled = true;
      guardToggle.title =
        "Only one LLM proxy is configured — set both LLM_BASE_URL_GUARDED and LLM_BASE_URL_UNGUARDED to enable the toggle.";
    }
    const srv = (cfg.mcp_servers || []).join(", ");
    $("modelLabel").textContent = [cfg.model, srv && `MCP: ${srv}`].filter(Boolean).join("  ·  ");
  } catch {
    $("modelLabel").textContent = "config unavailable";
  }

  try {
    const { prompts } = await (await fetch("/prompts")).json();
    const box = $("prompts");
    (prompts || []).forEach((p) => {
      const b = document.createElement("button");
      b.className = "chip";
      b.type = "button";
      b.dataset.group = p.group || "normal";
      b.title = p.note || "";
      b.innerHTML = `<span class="dot"></span>${Inspector.esc(p.label)}`;
      b.addEventListener("click", () => send(p.text));
      box.appendChild(b);
    });
  } catch {
    /* prompts are a convenience; the page works without them */
  }

  loadPolicies();

  /* Resuming a session: rebuild the thread from the traces. */
  const traces = await refreshInspector();
  traces.forEach((t) => {
    bubbleUser(t.user_message || "");
    bubbleBot(t.reply || "(no reply recorded)", t.outcome);
  });
  if (!traces.length) {
    const hint = document.createElement("div");
    hint.className = "empty";
    hint.id = "emptyState";
    hint.textContent = "Ask about a hotel — or pick one of the prompts above.";
    messages.appendChild(hint);
  }
}

guardToggle.addEventListener("click", (e) => {
  if (guardInput.disabled) { e.preventDefault(); return; }
  /* The click lands on the label, which toggles the input for us; read it
     after the event completes. */
  setTimeout(() => {
    const on = guardInput.checked;
    if (guardToggle.dataset.on !== String(on)) {
      guardToggle.dataset.on = String(on);
      renderPolicies();
      divider(on ? "guardrails on — guarded proxy, separate conversation" : "guardrails off — open proxy, separate conversation");
    }
  }, 0);
});

/* ---------- conversation ---------- */

async function send(text) {
  if (sending || !text.trim()) return;
  sending = true;
  $("sendBtn").disabled = true;
  $("emptyState")?.remove();

  bubbleUser(text);
  const dots = typing();

  try {
    const r = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: SESSION, guardrails: guardInput.checked }),
    });
    dots.remove();
    if (!r.ok) {
      bubbleBot(`The assistant is unavailable (${r.status}).`, "error");
    } else {
      const data = await r.json();
      bubbleBot(data.reply, data.outcome);
    }
  } catch {
    dots.remove();
    bubbleBot("Could not reach the assistant.", "error");
  } finally {
    sending = false;
    $("sendBtn").disabled = false;
    refreshInspector();
  }
}

function autosize() {
  const t = $("input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 140) + "px";
}

$("input").addEventListener("input", autosize);
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
});
$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("input");
  const text = t.value;
  t.value = "";
  autosize();
  send(text);
});

$("resetBtn").addEventListener("click", async () => {
  await fetch(`/reset?session_id=${encodeURIComponent(SESSION)}`, { method: "POST" });
  messages.innerHTML = `<div class="empty" id="emptyState">Ask about a hotel — or pick one of the prompts above.</div>`;
  inspBody.innerHTML = `<div class="empty">Send a message to see what the gateway did with it.</div>`;
  $("inspSummary").textContent = "";
});

boot();
