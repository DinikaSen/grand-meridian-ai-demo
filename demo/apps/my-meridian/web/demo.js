/* My Meridian presenter view: the signed-in guest's chat on the left; on the
   right, who the gateway sees, which tools that person may reach, the
   policies attached, and what happened on each turn. */

const $ = (id) => document.getElementById(id);
const messages = $("messages");
const inspBody = $("inspBody");
let sending = false;

if (window.marked && marked.setOptions) marked.setOptions({ breaks: true, gfm: true });
const md = (s) =>
  window.marked && window.DOMPurify
    ? DOMPurify.sanitize(marked.parse(String(s)))
    : Inspector.esc(s).replace(/\n/g, "<br>");

const scrollDown = () => requestAnimationFrame(() => (messages.scrollTop = messages.scrollHeight));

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

/* ---------- right pane ---------- */

async function loadIdentity(me) {
  $("idName").textContent = me.name || me.subject;
  $("idSub").textContent = [me.email || me.subject, (me.roles || []).join(", ")].filter(Boolean).join(" · ");
  try {
    const d = await (await fetch("/tools")).json();
    $("idCount").textContent = d.count;
    $("idTools").innerHTML = d.error
      ? `<span class="ipill warn">${Inspector.esc(d.error)}</span>`
      : (d.tools || []).map((t) => `<span class="ipill info" title="${Inspector.esc(t.description)}">${Inspector.esc(t.name)}</span>`).join("");
  } catch {
    $("idCount").textContent = "?";
  }
}

const polPill = (p) =>
  `<span class="ipill ok" title="${Inspector.esc(JSON.stringify(p.params || {}, null, 1))}">${Inspector.esc(p.name)}${p.version ? " " + Inspector.esc(p.version) : ""}</span>`;

function polList(entry) {
  if (!entry) return `<span class="ipill mute">not configured</span>`;
  if (entry.missing) return `<span class="who">${Inspector.esc(entry.context)}</span><span class="ipill warn">not found on the gateway</span>`;
  const pills = entry.policies.length ? entry.policies.map(polPill).join("") : `<span class="ipill mute">none</span>`;
  return `<span class="who">${Inspector.esc(entry.name || entry.context)}</span>${pills}`;
}

async function loadPolicies() {
  let p;
  try { p = await (await fetch("/api/policies")).json(); } catch { p = { ok: false, error: "could not load the policy list" }; }
  if (!p.ok) {
    $("polLlm").innerHTML = `<span class="ipill warn">policy list unavailable</span>`;
    $("polMcp").innerHTML = "";
    $("polNote").textContent = p.error || "";
    return;
  }
  $("polLlm").innerHTML = polList(p.llm);
  $("polMcp").innerHTML = polList(p.mcp.stay);
  $("polNote").textContent = "What is attached, not what fired. Hover a policy for its settings.";
}

async function refreshInspector() {
  try {
    const { traces } = await (await fetch("/traces")).json();
    Inspector.renderTraces(inspBody, traces);
    $("inspSummary").textContent = traces.length ? `${traces.length} turn${traces.length === 1 ? "" : "s"}` : "";
    return traces;
  } catch {
    return [];
  }
}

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
      body: JSON.stringify({ message: text }),
    });
    dots.remove();
    if (r.status === 401) bubbleBot("Your session has expired. Reload the page to sign in again.", "error");
    else if (!r.ok) bubbleBot(`The assistant is unavailable (${r.status}).`, "error");
    else {
      const d = await r.json();
      bubbleBot(d.reply, d.outcome);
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

async function boot() {
  let me = { signed_in: false };
  try { me = await (await fetch("/me")).json(); } catch {}
  if (!me.signed_in) { $("signedOut").hidden = false; return; }
  $("cols").hidden = false;

  try {
    const cfg = await (await fetch("/config")).json();
    $("modelLabel").textContent =
      `${cfg.model}  ·  LLM billed to ${cfg.user_token_to_llm ? "the user" : "the app"}`;
  } catch {}

  loadIdentity(me);
  loadPolicies();

  try {
    const { prompts } = await (await fetch("/prompts")).json();
    (prompts || []).forEach((p) => {
      const b = document.createElement("button");
      b.className = "chip";
      b.type = "button";
      b.dataset.group = p.group === "authz" ? "guardrail" : "normal";
      b.title = p.note || "";
      b.innerHTML = `<span class="dot"></span>${Inspector.esc(p.label)}`;
      b.addEventListener("click", () => send(p.text));
      $("prompts").appendChild(b);
    });
  } catch {}

  /* Rebuild the thread from the turns already sent from the account page. */
  const traces = await refreshInspector();
  traces.forEach((t) => { bubbleUser(t.user_message || ""); bubbleBot(t.reply || "(no reply recorded)", t.outcome); });
  if (!traces.length) {
    const hint = document.createElement("div");
    hint.className = "empty";
    hint.id = "emptyState";
    hint.textContent = "Ask about your stays — or pick one of the prompts above.";
    messages.appendChild(hint);
  }

  $("input").addEventListener("input", autosize);
  $("input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); }
  });
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = $("input").value;
    $("input").value = "";
    autosize();
    send(text);
  });
  $("resetBtn").addEventListener("click", async () => {
    await fetch("/reset", { method: "POST" });
    messages.innerHTML = `<div class="empty" id="emptyState">Ask about your stays — or pick one of the prompts above.</div>`;
    inspBody.innerHTML = `<div class="empty">Send a message to see what the gateway did with it.</div>`;
    $("inspSummary").textContent = "";
    loadIdentity(me);
  });
}

boot();
