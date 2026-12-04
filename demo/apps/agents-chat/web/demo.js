/* Presenter view: the guest's chat on the left, the calls behind each answer
   on the right. Everything in the right pane comes from /traces — what this
   app and the agents themselves reported. */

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
  const refused = outcome === "blocked" || outcome === "error";
  const b = document.createElement("div");
  b.className = "bubble bot" + (refused ? " refused" : "");
  b.innerHTML = md(text);
  messages.appendChild(b);
  if (outcome) {
    const tag = document.createElement("span");
    tag.className = `badge ${outcome}`;
    tag.textContent = { handed_over: "handed to booking agent", denied: "refused" }[outcome] || outcome.replace("_", " ");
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

/* ---------- setup strip ---------- */

let SETUP = null;

/* Who may do what. A description from setup.json, not a live read. The
   guardrails are shown struck through while the switch is off. */
function renderPolicies() {
  const agents = $("polAgents"), guard = $("polGuard"), note = $("polNote");
  if (!SETUP || SETUP.error) {
    agents.innerHTML = `<div class="pol-row"><span class="ipill warn">setup description unavailable</span></div>`;
    guard.innerHTML = "";
    return;
  }
  agents.innerHTML = (SETUP.agents || []).map((a) => `
    <div class="pol-row"><span class="pol-k">${Inspector.esc(a.name)}</span><span class="pol-v">
      <span class="ipill info" title="${Inspector.esc(a.type)} agent">role: ${Inspector.esc(a.role)}</span>
      ${(a.allowed || []).map((x) => `<span class="ipill ok">${Inspector.esc(x)}</span>`).join("")}
      ${(a.not_allowed || []).map((x) => `<span class="ipill block">not ${Inspector.esc(x)}</span>`).join("")}
    </span></div>`).join("");
  const on = guardInput.checked;
  guard.innerHTML = (SETUP.guardrails || [])
    .map((g) => `<span class="ipill ${on ? "ok" : "mute"}" title="${Inspector.esc(g.what)}" style="${on ? "" : "text-decoration:line-through"}">${Inspector.esc(g.name)}</span>`)
    .join("") + `<span class="cap" style="margin-left:6px">${on ? "on the LLM route in use" : "not on the route in use"}</span>`;
  note.textContent = "A description of the setup, not a live read. What actually happened is in the activity below.";
}

async function loadPolicies() {
  try { SETUP = await (await fetch("/api/setup")).json(); }
  catch { SETUP = { error: "could not load the setup description" }; }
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
    $("modelLabel").textContent = [(cfg.agents || []).join(" + "), cfg.model].filter(Boolean).join("  ·  ");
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
      divider(on ? "guardrails on — the agent uses the guarded LLM route" : "guardrails off — the agent uses the plain LLM route");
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
  inspBody.innerHTML = `<div class="empty">Send a message to see the calls behind the answer.</div>`;
  $("inspSummary").textContent = "";
});

boot();
