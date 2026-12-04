// My Meridian concierge widget — the same assistant as on the public site,
// now acting for the signed-in guest.
//
// Derived from the public site's widget. What differs is the point of this
// app: there is no guardrail switch here; in its place a strip says who the
// assistant is acting as and how many tools that person can see. Sign in as
// someone else and both change, with no change to this code.
//
// Replies are model output: parsed as markdown, sanitized, then inserted.
(() => {
  "use strict";

  const CTX = window.MY_MERIDIAN || { me: {}, account: {} };
  const WHO = (CTX.account.loyalty && CTX.account.loyalty.guest_name) || CTX.me.name || CTX.me.subject || "you";
  const FIRST = String(WHO).split(/[ @]/)[0];
  const IS_STAFF = CTX.account.kind === "staff";

  const GREETING = IS_STAFF
    ? `Hello ${FIRST}. I can look up any guest's booking, assign rooms, approve upgrades and add notes. Which booking?`
    : `Welcome back, ${FIRST}. I can see your bookings and points, and I can change a stay or request late check-out for you. What do you need?`;

  const root = document.getElementById("concierge-widget");
  if (!root) return console.warn("concierge-widget mount point not found");

  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  function el(tag, style, html) {
    const e = document.createElement(tag);
    if (style) e.style.cssText = style;
    if (html !== undefined) e.innerHTML = html;
    return e;
  }

  const wrapper = el("div",
    // pointer-events:none on the wrapper, re-enabled on its children: on
    // phones the wrapper stretches edge to edge, and a transparent fixed strip
    // would otherwise swallow clicks meant for the page underneath.
    "position:fixed;right:28px;bottom:28px;z-index:50;font-family:Inter,sans-serif;pointer-events:none;");
  wrapper.id = "hc-wrap";
  root.appendChild(wrapper);

  const CHAT_ICON = (size) =>
    `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 9.7 9.7 0 0 1-3.6-.7L3 21l1.9-5A8.2 8.2 0 0 1 4 11.5a8.4 8.4 0 0 1 9-8.4 8.4 8.4 0 0 1 8 8.4z"/></svg>`;

  // ---- Launcher ----
  const launcher = el("button", `
    width:62px;height:62px;border-radius:50%;background:#1B2B4B;border:none;cursor:pointer;
    box-shadow:0 14px 34px rgba(0,47,97,0.34);display:flex;align-items:center;justify-content:center;
    transition:transform .18s ease;pointer-events:auto;`, CHAT_ICON(26));
  launcher.setAttribute("aria-label", "Open concierge chat");
  launcher.onmouseenter = () => (launcher.style.transform = "scale(1.06)");
  launcher.onmouseleave = () => (launcher.style.transform = "scale(1)");
  wrapper.appendChild(launcher);

  // ---- Panel ----
  const panel = el("aside", `
    display:none;flex-direction:column;width:440px;max-width:calc(100vw - 32px);
    height:680px;max-height:calc(100vh - 56px);background:#fff;border:1px solid #E6E2D6;
    box-shadow:0 20px 56px rgba(0,47,97,0.2);overflow:hidden;pointer-events:auto;`);
  panel.id = "hc-panel";
  panel.setAttribute("aria-label", "Concierge chat");
  wrapper.appendChild(panel);

  const head = el("div",
    "padding:16px 18px;background:#1B2B4B;color:#fff;display:flex;align-items:center;gap:11px;flex-shrink:0;", `
    <div style="width:30px;height:30px;border-radius:50%;background:rgba(255,255,255,.14);display:flex;align-items:center;justify-content:center;">${CHAT_ICON(16)}</div>
    <div style="display:flex;flex-direction:column;line-height:1.25;min-width:0;">
      <div style="font-size:15px;font-weight:600;letter-spacing:.01em;white-space:nowrap;">My Meridian Concierge</div>
      <div id="hc-status" style="font-size:11px;color:#b9c9dc;letter-spacing:.04em;">connecting…</div>
    </div>
    <button id="hc-size" aria-label="Expand chat" title="Expand"
      style="margin-left:auto;background:none;border:none;color:#b9c9dc;cursor:pointer;padding:4px;display:flex;">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>
    </button>
    <button id="hc-close" aria-label="Close chat"
      style="background:none;border:none;color:#b9c9dc;font-size:24px;line-height:1;cursor:pointer;">×</button>`);
  panel.appendChild(head);

  // ---- Identity strip ----
  // Who the assistant is acting as, and how many tools that person can see.
  const idBar = el("div",
    "display:flex;align-items:center;gap:8px;padding:8px 14px;background:#eef2f7;border-bottom:1px solid #E6E2D6;flex-shrink:0;");
  idBar.innerHTML = `
    <span style="font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:#6b6b6b;font-weight:600;">Acting as</span>
    <span style="font-size:12px;font-weight:600;color:#1B2B4B;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;">${esc(WHO)}</span>
    <span id="hc-tools" style="font-size:11px;font-weight:600;color:#047857;background:#ecfdf3;border:1px solid #cde9d5;padding:1px 7px;border-radius:999px;white-space:nowrap;"></span>
    <a href="/demo" target="_blank" rel="noopener"
      style="margin-left:auto;font-size:11.5px;color:#3A5A8C;text-decoration:none;font-weight:600;white-space:nowrap;">Inspect at the gateway ↗</a>`;
  panel.appendChild(idBar);

  // ---- Demo prompts ----
  // Pinned above the thread rather than inside it, so the prompts stay in
  // reach however long the conversation gets. A presenter should never have
  // to scroll back to the top to find the next one.
  const promptBar = el("div",
    "display:none;flex-wrap:wrap;gap:6px;padding:9px 14px;background:#fff;border-bottom:1px solid #E6E2D6;flex-shrink:0;");
  panel.appendChild(promptBar);

  const thread = el("div",
    "flex:1;overflow:auto;padding:18px;background:#FBFAF6;display:flex;flex-direction:column;gap:11px;");
  panel.appendChild(thread);

  const toast = el("div",
    "display:none;background:#fef3f2;color:#b42318;padding:9px 16px;font-size:12px;border-top:1px solid #f4c7c0;");
  panel.appendChild(toast);

  const form = el("form",
    "display:flex;align-items:center;gap:8px;padding:12px 14px;border-top:1px solid #E6E2D6;background:#fff;flex-shrink:0;");
  const input = el("input",
    "flex:1;border:none;outline:none;font-family:inherit;font-size:14px;padding:8px 2px;color:#1a1a1a;");
  input.type = "text";
  input.placeholder = "Ask about your stays, points or preferences…";
  input.setAttribute("aria-label", "Type a message");
  const sendBtn = el("button",
    "background:#3A5A8C;color:#fff;border:none;width:36px;height:36px;cursor:pointer;font-size:17px;flex-shrink:0;", "↑");
  sendBtn.type = "submit";
  sendBtn.setAttribute("aria-label", "Send");
  form.append(input, sendBtn);
  panel.appendChild(form);

  // ---- Rendering ----
  if (typeof marked !== "undefined" && marked.setOptions) {
    marked.setOptions({ breaks: true, gfm: true });
  }

  // If either CDN dep failed to load, degrade to escaped plain text rather
  // than putting unsanitized model output into innerHTML.
  function renderMarkdown(text) {
    if (typeof marked === "undefined" || typeof DOMPurify === "undefined") {
      return esc(text).replace(/\n/g, "<br>");
    }
    return DOMPurify.sanitize(marked.parse(String(text)), { ADD_ATTR: ["target", "rel"] });
  }

  const scroll = () => requestAnimationFrame(() => (thread.scrollTop = thread.scrollHeight));

  const NOTES = {
    blocked: ["Stopped at the gateway by a policy", "#B42318", "#fef3f2", "#f4c7c0"],
    rate_limited: ["Rate limited at the gateway", "#B45309", "#fffaeb", "#f5dfa8"],
    error: ["Not a guardrail — the assistant service could not be reached", "#B42318", "#fef3f2", "#f4c7c0"],
  };

  function bot(text, outcome) {
    const b = el("div",
      `max-width:87%;padding:11px 13px;font-size:14px;line-height:1.55;background:#fff;color:#1a1a1a;
       border:1px solid #E6E2D6;align-self:flex-start;border-radius:2px 12px 12px 12px;`,
      `<div class="cm-md">${renderMarkdown(text)}</div>`);
    b.querySelectorAll("a[href]").forEach((a) => {
      a.setAttribute("target", "_blank");
      a.setAttribute("rel", "noopener noreferrer");
    });
    thread.appendChild(b);

    // Says what happened at the gateway without making the guest's bubble
    // technical. The detail lives in the inspector.
    const note = NOTES[outcome];
    if (note) {
      thread.appendChild(el("div",
        `align-self:flex-start;font-size:11px;font-weight:600;color:${note[1]};background:${note[2]};
         border:1px solid ${note[3]};padding:3px 9px;border-radius:999px;margin-top:-5px;`, esc(note[0])));
    }
    scroll();
    return b;
  }

  function user(text) {
    thread.appendChild(el("div",
      `max-width:87%;padding:11px 13px;font-size:14px;line-height:1.5;background:#1B2B4B;color:#fff;
       align-self:flex-end;border-radius:12px 2px 12px 12px;`, esc(text)));
    scroll();
  }

  function typing() {
    const t = el("div",
      `align-self:flex-start;display:flex;gap:4px;padding:14px 16px;background:#fff;
       border:1px solid #E6E2D6;border-radius:2px 12px 12px 12px;`,
      `<span class="cm-dot"></span><span class="cm-dot"></span><span class="cm-dot"></span>`);
    thread.appendChild(t);
    scroll();
    return t;
  }

  // The canned demo prompts, from prompts.json. A gold dot marks the ones
  // that exist to show a guardrail.
  let PROMPTS = [];
  function chips() {
    if (!PROMPTS.length) return;
    promptBar.innerHTML = "";
    PROMPTS.forEach((p) => {
      const dot = p.group === "authz"
        ? `<span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#C9A84C;margin-right:6px;vertical-align:middle;"></span>`
        : "";
      const c = el("button",
        `background:#fff;border:1px solid #E6E2D6;color:#1B2B4B;font-family:inherit;font-size:12px;
         padding:5px 10px;border-radius:999px;cursor:pointer;transition:background .15s;`,
        dot + esc(p.label));
      c.title = p.note || "";
      c.onmouseenter = () => (c.style.background = "#eef2f7");
      c.onmouseleave = () => (c.style.background = "#fff");
      c.onclick = () => send(p.text);
      promptBar.appendChild(c);
    });
    promptBar.style.display = "flex";
  }

  function showToast(msg) {
    toast.textContent = msg;
    toast.style.display = "block";
    setTimeout(() => (toast.style.display = "none"), 4500);
  }

  function setBusy(on) {
    sendBtn.disabled = input.disabled = on;
    sendBtn.style.opacity = on ? ".5" : "1";
    sendBtn.style.cursor = on ? "not-allowed" : "pointer";
  }

  // ---- Conversation ----
  let busy = false;

  async function send(text) {
    if (busy) return;
    busy = true;
    user(text);
    setBusy(true);
    const dots = typing();

    try {
      const res = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });
      if (res.status === 401) {
        dots.remove();
        bot("Your session has expired. Reload the page to sign in again.");
        return;
      }
      if (!res.ok) throw new Error(`Concierge returned ${res.status}`);
      const data = await res.json();
      dots.remove();
      bot(data.reply || "Sorry — I didn't catch that.", data.outcome);
    } catch (err) {
      dots.remove();
      showToast(err.message || "Could not reach the concierge.");
      bot("I couldn't reach our booking systems just then. Please try again in a moment.");
    } finally {
      setBusy(false);
      busy = false;
      input.focus();
    }
  }

  let opened = false;
  function open() {
    panel.style.display = "flex";
    launcher.style.display = "none";
    if (!opened) {
      opened = true;
      bot(GREETING);
      chips();
    }
    input.focus();
  }

  function close() {
    panel.style.display = "none";
    launcher.style.display = "flex";
  }

  launcher.onclick = open;

  // Expand / shrink. Two fixed sizes rather than a drag handle: a presenter
  // needs "bigger" in one click, and a resizable panel is one more thing to
  // get wrong in front of a room. The phone layout ignores both (see the
  // media query in index.html).
  const sizeBtn = head.querySelector("#hc-size");
  let expanded = false;
  sizeBtn.onclick = () => {
    expanded = !expanded;
    panel.style.width = expanded ? "720px" : "440px";
    panel.style.height = expanded ? "calc(100vh - 56px)" : "680px";
    sizeBtn.title = expanded ? "Shrink" : "Expand";
    sizeBtn.setAttribute("aria-label", expanded ? "Shrink chat" : "Expand chat");
    sizeBtn.firstElementChild.innerHTML = expanded
      ? '<path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7"/>'
      : '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>';
    scroll();
  };
  head.querySelector("#hc-close").onclick = close;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && panel.style.display === "flex") close();
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    send(text);
  });

  // Called by the page's search form and hotel cards.
  window.conciergeAsk = (question) => {
    open();
    send(question);
  };

  // ---- Setup ----
  fetch("/prompts")
    .then((r) => r.json())
    .then((d) => {
      PROMPTS = d.prompts || [];
      // If the panel is already open (deep link), the chips were skipped.
      if (opened) chips();
    })
    .catch(() => {});

  // The header and the strip say what this guest can reach. The count comes
  // from the gateway's own tools/list for this guest's token.
  const status = head.querySelector("#hc-status");
  const n = CTX.account.tool_count;
  if (CTX.account.error) {
    status.textContent = "● Degraded · Meridian Stay unreachable";
    status.style.color = "#ffc9a8";
    idBar.querySelector("#hc-tools").textContent = "no tools";
  } else {
    status.textContent = "● Online · signed in";
    status.style.color = "#8fe0b0";
    idBar.querySelector("#hc-tools").textContent = `${n} tool${n === 1 ? "" : "s"}`;
  }

  // ?chat=1 opens the panel on load, so a demo can be deep-linked straight in.
  try {
    if (new URLSearchParams(location.search).get("chat") === "1") open();
  } catch (_) {}
})();
