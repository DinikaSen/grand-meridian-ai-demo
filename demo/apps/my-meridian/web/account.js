// My Meridian account page.
//
// Signed out it is a sign-in page. Signed in it shows the guest's stays,
// points and preferences — every one of them fetched from the Stay MCP proxy
// with this guest's own token — and loads the concierge widget, which can now
// act for them. For a member of staff the same page becomes the front desk's.
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (s) =>
    String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  const SHOTS = {
    "MER-LON": "photo-1542314831-068cd1dbfeeb",
    "MER-NYC": "photo-1455587734955-081b22074882",
    "MER-SIN": "photo-1582719508461-905c673771fd",
    "MER-DXB": "photo-1566073771259-6a8506099945",
    "MER-CMB": "photo-1611892440504-42a792e24d32",
  };
  const shotFor = (code) =>
    `https://images.unsplash.com/${SHOTS[code] || "photo-1631049307264-da0ec9d70304"}?auto=format&fit=crop&w=800&q=80`;

  const fmtDate = (iso) => {
    const d = new Date(iso + "T00:00:00");
    return isNaN(d) ? iso : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  };

  const STATUS = {
    confirmed: ["Confirmed", "text-[#047857] bg-[#ecfdf3] border-[#cde9d5]"],
    in_house: ["Checked in", "text-blue bg-[#eef3fb] border-[#cfe0f3]"],
    cancelled: ["Cancelled", "text-[#b42318] bg-[#fef3f2] border-[#f4c7c0]"],
  };

  const stat = (value, label) =>
    `<div><div class="serif text-[30px] font-semibold text-navy leading-none">${esc(value)}</div>
     <div class="text-[10px] tracking-[0.16em] uppercase text-muted font-semibold mt-2">${esc(label)}</div></div>`;

  function stayCard(b) {
    const [label, tone] = STATUS[b.status] || [b.status, "text-muted bg-sand border-line"];
    const extras = [
      b.room_number ? `Room ${b.room_number}` : null,
      b.late_checkout_until ? `Late check-out ${b.late_checkout_until}` : null,
      b.upgrade_status ? `Upgrade ${b.upgrade_status}` : null,
    ].filter(Boolean);
    return `
      <article class="flex flex-col">
        <div class="shot aspect-[4/3] bg-cover bg-center" style="background-image:url('${shotFor(b.property_code)}')"></div>
        <div class="mt-5 flex flex-col flex-1">
          <div class="flex items-center gap-2 mb-1.5">
            <span class="text-[10px] tracking-[0.18em] uppercase text-gold font-semibold">${esc(b.city || "")}</span>
            <span class="text-[10.5px] font-semibold px-2 py-0.5 border ${tone}">${esc(label)}</span>
          </div>
          <h3 class="serif font-semibold text-[20px] leading-snug text-navy mb-1.5">${esc(b.property_name)}</h3>
          <div class="text-[13px] text-ink mb-1">${esc(fmtDate(b.check_in))} → ${esc(fmtDate(b.check_out))}
            <span class="text-muted">· ${esc(b.nights)} night${b.nights === 1 ? "" : "s"}</span></div>
          <div class="text-[13px] text-muted mb-1">${esc(b.room_name)} · ${esc(b.guests)} guest${b.guests === 1 ? "" : "s"}</div>
          ${extras.length ? `<div class="text-[12.5px] text-blue mb-1">${esc(extras.join(" · "))}</div>` : ""}
          <div class="font-mono text-[11px] tracking-wide text-muted mb-4">${esc(b.confirmation_code)}</div>
          <button data-ask="${esc(b.confirmation_code)}" data-hotel="${esc(b.property_name)}"
            class="text-[13px] font-semibold text-blue hover:text-navy transition text-left mt-auto pt-1">
            Ask about this stay →
          </button>
        </div>
      </article>`;
  }

  function renderGuest(me, acct) {
    const l = acct.loyalty || {};
    const first = (l.guest_name || me.name || "").split(" ")[0] || "there";
    $("whoName").textContent = l.guest_name || me.name || me.subject;
    $("whoTier").textContent = l.tier_name ? l.tier_name.replace("Meridian Circle ", "") + " member" : "";
    $("welcome").textContent = `Welcome back, ${first}.`;
    $("welcomeSub").textContent = l.member_number
      ? `Meridian Circle ${l.member_number} · member since ${fmtDate(l.member_since)}`
      : "";

    const upcoming = (acct.bookings || []).filter((b) => b.status === "confirmed" || b.status === "in_house");
    $("statRow").innerHTML =
      stat((l.points || 0).toLocaleString(), "points") +
      stat((l.tier || "—").replace(/^./, (c) => c.toUpperCase()), "tier") +
      stat(String(upcoming.length), upcoming.length === 1 ? "upcoming stay" : "upcoming stays");

    const grid = $("staysGrid");
    grid.innerHTML = (acct.bookings || []).length
      ? acct.bookings.map(stayCard).join("")
      : `<div class="md:col-span-3 border border-line p-8 text-center text-sm text-muted">No bookings on your account yet.</div>`;

    $("circleTitle").textContent = l.tier_name || "Meridian Circle";
    $("circleSub").textContent = l.next_tier
      ? `${(l.points_to_next_tier || 0).toLocaleString()} points to ${l.next_tier.replace(/^./, (c) => c.toUpperCase())}`
      : "You are at our highest tier.";
    const total = (l.points || 0) + (l.points_to_next_tier || 0);
    const pct = l.next_tier && total ? Math.round(((l.points || 0) / total) * 100) : 100;
    $("circleBar").innerHTML =
      `<div class="h-1.5 bg-line"><div class="h-1.5 bg-gold" style="width:${pct}%"></div></div>`;
    $("benefits").innerHTML = (l.benefits || [])
      .map((b) => `<li class="flex gap-3"><span class="text-gold">◆</span><span>${esc(b)}</span></li>`)
      .join("");

    const LABELS = { floor: "Floor", bed: "Bed", pillow: "Pillow", newspaper: "Newspaper", dietary: "Dietary" };
    $("prefList").innerHTML = Object.entries(acct.preferences || {})
      .map(([k, v]) => `<div><dt class="text-[10px] tracking-[0.16em] uppercase text-muted font-semibold mb-1">${esc(LABELS[k] || k)}</dt>
        <dd class="text-navy font-medium">${esc(String(v).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()))}</dd></div>`)
      .join("");
  }

  // The same page, for someone whose token carries the front-desk role: no
  // stays of their own, and tools a guest never sees.
  function renderStaff(me, acct) {
    $("whoName").textContent = me.name || me.subject;
    $("whoTier").textContent = "Front desk";
    $("welcome").textContent = "Front desk.";
    $("welcomeSub").textContent = "Look up any guest's booking, assign rooms and approve upgrades.";
    $("statRow").innerHTML = stat(String(acct.tool_count), "tools available");
    $("staysKicker").textContent = "Guest bookings";
    $("staysTitle").textContent = "Find a booking";
    $("staysSub").textContent = "Staff tools on the Meridian Stay service — not available to guests.";
    $("staysGrid").innerHTML = `
      <form id="lookup" class="md:col-span-3 bg-sand border border-line p-4 flex flex-col md:flex-row gap-3 max-w-[640px]">
        <input id="lookupCode" class="flex-1 bg-white border border-line px-3 py-3 text-sm font-mono outline-none"
               placeholder="Confirmation code, e.g. MER9KD71" autocomplete="off">
        <button class="bg-blue hover:bg-navy transition text-white px-6 py-3 text-sm font-semibold tracking-wide uppercase">Look up</button>
      </form>`;
    $("lookup").addEventListener("submit", (e) => {
      e.preventDefault();
      const code = $("lookupCode").value.trim();
      if (code && window.conciergeAsk) window.conciergeAsk(`Find the booking ${code} and tell me who it is for and its current status.`);
    });
    $("more").hidden = true;
  }

  function renderUnknown(me, acct) {
    $("whoName").textContent = me.name || me.subject;
    $("welcome").textContent = "Welcome.";
    $("welcomeSub").textContent =
      acct.message || acct.error || "We could not find a Meridian Circle membership for this sign-in.";
    $("stays").hidden = true;
    $("more").hidden = true;
  }

  function loadScript(src) {
    const s = document.createElement("script");
    s.src = src;
    document.body.appendChild(s);
  }

  async function boot() {
    const params = new URLSearchParams(location.search);
    let me = { signed_in: false }, cfg = {};
    try { me = await (await fetch("/me")).json(); } catch {}
    try { cfg = await (await fetch("/config")).json(); } catch {}

    // The brand link leads back to the public hotel site, when one is configured.
    document.querySelectorAll(".site-link").forEach((a) => (a.href = cfg.hotel_site_url || "/"));

    if (!me.signed_in) {
      $("signedOut").hidden = false;
      const err = params.get("error");
      if (err) {
        $("loginErr").hidden = false;
        $("loginErr").textContent = `Sign-in failed: ${err}${params.get("detail") ? " — " + params.get("detail") : ""}`;
      }
      return;
    }
    // Drop a stale sign-in error from the URL, but keep ?chat=1 for the widget.
    if (params.has("error")) history.replaceState(null, "", "/");
    $("signedIn").hidden = false;

    let acct = {};
    try { acct = await (await fetch("/api/account")).json(); } catch { acct = { error: "could not load your account" }; }

    if (acct.kind === "guest") renderGuest(me, acct);
    else if (acct.kind === "staff") renderStaff(me, acct);
    else renderUnknown(me, acct);

    $("staysGrid").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ask]");
      if (btn && window.conciergeAsk) {
        window.conciergeAsk(`Tell me about my booking ${btn.dataset.ask} at ${btn.dataset.hotel} — dates, room and anything I should know.`);
      }
    });

    $("logoutBtn").addEventListener("click", async () => {
      await fetch("/logout", { method: "POST" });
      location.href = "/";
    });

    // The widget needs to know who it is talking for.
    window.MY_MERIDIAN = { me, account: acct };
    loadScript("/static/widget.js");
  }

  boot();
})();
