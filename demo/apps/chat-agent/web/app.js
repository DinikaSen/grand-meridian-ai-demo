/* Chat page behaviour. */

const SESSION = "s-" + Math.random().toString(36).slice(2, 10);

const $ = (id) => document.getElementById(id);
const messages = $("messages");
const inspBody = $("inspBody");
const guardToggle = $("guardToggle");
const guardInput = $("guardInput");

let sending = false;

/* ---------- setup ---------- */

async function boot() {
  try {
    const cfg = await (await fetch("/config")).json();
    guardInput.checked = cfg.guardrails_default;
    guardToggle.dataset.on = String(cfg.guardrails_default);

    if (!cfg.toggle_available) {
      // Only one proxy is configured, so the switch would move and change
      // nothing. Saying so is better than letting someone demo a toggle that
      // does not toggle.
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
    box.innerHTML = "";
    (prompts || []).forEach((p) => {
      const b = document.createElement("button");
      b.className = "chip";
      b.type = "button";
      b.dataset.group = p.group || "normal";
      b.title = p.note || "";
      b.innerHTML = `<span class="dot"></span>${Inspector.esc(p.label)}`;
      b.addEventListener("click", () => {
        $("input").value = p.text;
        $("input").focus();
        autosize();
      });
      box.appendChild(b);
    });
  } catch {
    /* prompts are a convenience; the app works without them */
  }
}

guardToggle.addEventListener("click", (e) => {
  if (guardInput.disabled) { e.preventDefault(); return; }
  // The click lands on the label, which toggles the input for us; read it
  // after the event completes.
  setTimeout(() => { guardToggle.dataset.on = String(guardInput.checked); }, 0);
});

/* ---------- messages ---------- */

function addMessage(who, text, badge) {
  $("emptyState")?.remove();
  const el = document.createElement("div");
  el.className = `msg ${who}`;
  el.innerHTML = `
    <div class="who">${who === "user" ? "You" : who === "system" ? "" : "Meridian"}</div>
    <div class="body">${Inspector.esc(text)}${
      badge ? `<br><span class="badge ${Inspector.esc(badge)}">${Inspector.esc(badge)}</span>` : ""
    }</div>`;
  messages.appendChild(el);
  messages.scrollTop = messages.scrollHeight;
  return el;
}

async function refreshInspector() {
  try {
    const { traces } = await (await fetch(`/traces?session_id=${encodeURIComponent(SESSION)}`)).json();
    Inspector.renderTraces(inspBody, traces);
    const last = traces && traces[traces.length - 1];
    $("inspSummary").textContent = last
      ? `${traces.length} turn${traces.length === 1 ? "" : "s"}`
      : "";
  } catch {
    /* the chat still works without the panel */
  }
}

async function send(text) {
  if (sending || !text.trim()) return;
  sending = true;
  $("sendBtn").disabled = true;

  addMessage("user", text);
  const pending = addMessage("assistant", "…");

  try {
    const r = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        session_id: SESSION,
        guardrails: guardInput.checked,
      }),
    });

    if (!r.ok) {
      pending.querySelector(".body").textContent =
        `The assistant is unavailable (${r.status}).`;
    } else {
      const data = await r.json();
      pending.querySelector(".body").innerHTML =
        `${Inspector.esc(data.reply)}<br><span class="badge ${Inspector.esc(data.outcome)}">${Inspector.esc(data.outcome)}</span>`;
    }
  } catch (err) {
    pending.querySelector(".body").textContent = "Could not reach the assistant.";
  } finally {
    sending = false;
    $("sendBtn").disabled = false;
    messages.scrollTop = messages.scrollHeight;
    refreshInspector();
  }
}

/* ---------- composer ---------- */

function autosize() {
  const t = $("input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 160) + "px";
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
  messages.innerHTML = `<div class="empty" id="emptyState">Ask about rooms, rates or a property — or pick one of the prompts above.</div>`;
  inspBody.innerHTML = `<div class="empty">Send a message to see what the gateway did with it.</div>`;
  $("inspSummary").textContent = "";
});

boot();
