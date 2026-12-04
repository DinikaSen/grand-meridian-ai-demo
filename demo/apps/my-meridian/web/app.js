/* My Meridian — chat for a signed-in guest. */

const $ = (id) => document.getElementById(id);
let sending = false;

/* ---------- boot ---------- */

async function boot() {
  const params = new URLSearchParams(location.search);
  const err = params.get("error");

  let me;
  try {
    me = await (await fetch("/me")).json();
  } catch {
    me = { signed_in: false };
  }

  if (!me.signed_in) {
    $("signinWrap").hidden = false;
    if (err) {
      const box = $("loginErr");
      box.hidden = false;
      box.textContent = `${err}${params.get("detail") ? ": " + params.get("detail") : ""}`;
    }
    return;
  }

  // Drop the query string so a reload does not re-show a stale error.
  if (location.search) history.replaceState(null, "", "/");

  $("app").hidden = false;
  renderWho(me);
  loadTools();
  loadPrompts();
}

function renderWho(me) {
  const roles = (me.roles || []).map((r) => `<span class="role">${Inspector.esc(r)}</span>`).join("");
  $("whoCard").innerHTML = `
    <div class="nm">${Inspector.esc(me.name || me.subject)}</div>
    <div class="sub">${Inspector.esc(me.email || me.subject)}</div>
    ${roles ? `<div class="roles">${roles}</div>` : ""}
    <div class="toolcount">
      <span class="n" id="toolN">–</span>
      <span class="lb">tools available to you</span>
    </div>
    <div class="toollist" id="toolList"></div>`;
}

/* The tool list is the demo's sharpest moment: sign in as someone else,
   reload, and the number changes. No chat turn needed to show it. */
async function loadTools() {
  try {
    const d = await (await fetch("/tools")).json();
    $("toolN").textContent = d.count;
    $("toolList").innerHTML = (d.tools || [])
      .map((t) => `<div class="t" title="${Inspector.esc(t.description)}">${Inspector.esc(t.name)}</div>`)
      .join("");
    if (d.error) {
      $("toolList").innerHTML =
        `<div style="color:var(--danger);font-size:12px;padding-top:6px">${Inspector.esc(d.error)}</div>`;
    }
  } catch {
    $("toolN").textContent = "?";
  }
}

async function loadPrompts() {
  try {
    const { prompts } = await (await fetch("/prompts")).json();
    const box = $("prompts");
    box.innerHTML = "";
    (prompts || []).forEach((p) => {
      const b = document.createElement("button");
      b.className = "chip";
      b.type = "button";
      b.dataset.group = p.group === "authz" ? "guardrail" : "normal";
      b.title = p.note || "";
      b.innerHTML = `<span class="dot"></span>${Inspector.esc(p.label)}`;
      b.addEventListener("click", () => {
        $("input").value = p.text;
        $("input").focus();
        autosize();
      });
      box.appendChild(b);
    });
  } catch { /* optional */ }
}

/* ---------- chat ---------- */

function addMessage(who, text, badge) {
  $("emptyState")?.remove();
  const el = document.createElement("div");
  el.className = `msg ${who}`;
  el.innerHTML = `
    <div class="who">${who === "user" ? "You" : "Meridian"}</div>
    <div class="body">${Inspector.esc(text)}${
      badge ? `<br><span class="badge ${Inspector.esc(badge)}">${Inspector.esc(badge)}</span>` : ""
    }</div>`;
  $("messages").appendChild(el);
  $("messages").scrollTop = $("messages").scrollHeight;
  return el;
}

async function refreshInspector() {
  try {
    const { traces } = await (await fetch("/traces")).json();
    Inspector.renderTraces($("inspBody"), traces);
    $("inspSummary").textContent = traces.length
      ? `${traces.length} turn${traces.length === 1 ? "" : "s"}`
      : "";
    const last = traces[traces.length - 1];
    const step = last && (last.steps || [])[0];
    if (step && step.attribution) {
      $("attrNote").textContent =
        step.attribution === "user" ? "LLM billed to you" : "LLM billed to the app";
    }
  } catch { /* chat still works without the panel */ }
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
      body: JSON.stringify({ message: text }),
    });

    if (r.status === 401) {
      // The session expired mid-demo. Say so plainly rather than showing a
      // failure that looks like the gateway refusing.
      pending.querySelector(".body").textContent =
        "Your session has expired. Reload the page to sign in again.";
    } else if (!r.ok) {
      pending.querySelector(".body").textContent = `The assistant is unavailable (${r.status}).`;
    } else {
      const d = await r.json();
      pending.querySelector(".body").innerHTML =
        `${Inspector.esc(d.reply)}<br><span class="badge ${Inspector.esc(d.outcome)}">${Inspector.esc(d.outcome)}</span>`;
    }
  } catch {
    pending.querySelector(".body").textContent = "Could not reach the assistant.";
  } finally {
    sending = false;
    $("sendBtn").disabled = false;
    $("messages").scrollTop = $("messages").scrollHeight;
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
  await fetch("/reset", { method: "POST" });
  $("messages").innerHTML =
    `<div class="empty" id="emptyState">Ask about your bookings, your points, or a late check-out.</div>`;
  $("inspBody").innerHTML = `<div class="empty">Send a message to see what the gateway did with it.</div>`;
  $("inspSummary").textContent = "";
  loadTools();
});

$("logoutBtn").addEventListener("click", async () => {
  await fetch("/logout", { method: "POST" });
  location.href = "/";
});

boot();
