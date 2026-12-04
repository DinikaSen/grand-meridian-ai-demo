// Landing page behaviour: the hotel grid (fed by the Concierge MCP server
// through /api/properties) and the hero search form, which hands its query to
// the concierge widget rather than running a booking flow of its own.
(() => {
  "use strict";

  const grid = document.getElementById("grid");
  const src = document.getElementById("src");

  // Stock photography, fixed per property so a hotel always shows the same
  // picture. The MCP directory carries no imagery.
  const SHOTS = {
    "MER-LON": "photo-1542314831-068cd1dbfeeb",
    "MER-NYC": "photo-1455587734955-081b22074882",
    "MER-SIN": "photo-1582719508461-905c673771fd",
    "MER-DXB": "photo-1566073771259-6a8506099945",
    "MER-CMB": "photo-1611892440504-42a792e24d32",
  };
  const FALLBACK_SHOT = "photo-1631049307264-da0ec9d70304";
  const shotFor = (code) =>
    `https://images.unsplash.com/${SHOTS[code] || FALLBACK_SHOT}?auto=format&fit=crop&w=800&q=80`;

  const esc = (s) =>
    String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function skeleton() {
    grid.innerHTML = Array.from({ length: 3 })
      .map(
        () => `<div class="animate-pulse">
          <div class="bg-line aspect-[4/3]"></div>
          <div class="h-4 bg-line mt-5 w-3/4"></div>
          <div class="h-3 bg-line mt-3 w-1/2"></div>
        </div>`
      )
      .join("");
  }

  function card(p) {
    return `
      <article class="flex flex-col group">
        <div class="shot aspect-[4/3] bg-cover bg-center" style="background-image:url('${shotFor(p.property_code)}')"></div>
        <div class="mt-5 flex flex-col flex-1">
          <div class="text-[10px] tracking-[0.18em] uppercase text-gold font-semibold mb-1.5">${esc(p.city)} · ${esc(p.country)}</div>
          <h3 class="serif font-semibold text-[20px] leading-snug text-navy mb-1.5">${esc(p.name)}</h3>
          <div class="flex items-center gap-2 text-[13px] text-muted mb-3">
            <span class="text-navy font-semibold">${esc(p.rooms)}</span>
            <span>rooms</span>
            <span class="text-line">|</span>
            <span class="font-mono text-[11px] tracking-wide">${esc(p.property_code)}</span>
          </div>
          <p class="text-[13px] text-muted leading-relaxed mb-4">${esc(p.description || "")}</p>
          <button data-ask="${esc(p.name)}"
            class="text-[13px] font-semibold text-blue hover:text-navy transition text-left mt-auto pt-1">
            Ask about this hotel →
          </button>
        </div>
      </article>`;
  }

  async function load() {
    skeleton();
    try {
      const res = await fetch("/api/properties");
      const data = await res.json();
      const items = data.properties || [];
      if (!items.length) throw new Error(data.error || "no hotels returned");
      grid.innerHTML = items.map(card).join("");
      src.textContent = `· ${items.length} hotels`;
    } catch (err) {
      // The page stays usable and says why, rather than showing an empty grid.
      grid.innerHTML = `<div class="md:col-span-3 border border-line p-8 text-center">
        <div class="text-navy font-semibold mb-1">The hotel directory is unavailable right now</div>
        <div class="text-sm text-muted">${esc(err.message)}</div>
        <div class="text-sm text-muted mt-2">The concierge chat may still work — try asking it directly.</div>
      </div>`;
      src.textContent = "";
    }
  }

  // "Ask about this hotel" and the hero search both open the concierge with a
  // composed question. window.conciergeAsk is published by widget.js.
  grid.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ask]");
    if (btn && window.conciergeAsk) {
      window.conciergeAsk(
        `Tell me about ${btn.dataset.ask} — where is it, what is there to do, and where can I eat?`
      );
    }
  });

  const form = document.getElementById("search");
  const inDate = document.getElementById("s-in");
  const outDate = document.getElementById("s-out");

  // Default to a plausible stay so the demo needs no typing: next week, 2 nights.
  const iso = (d) => d.toISOString().slice(0, 10);
  inDate.value = iso(new Date(Date.now() + 7 * 864e5));
  outDate.value = iso(new Date(Date.now() + 9 * 864e5));
  inDate.min = outDate.min = iso(new Date());

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const hotel = document.getElementById("s-hotel");
    const room = document.getElementById("s-room");
    const adults = document.getElementById("s-adults").value;
    const nights = Math.max(1, Math.round((new Date(outDate.value) - new Date(inDate.value)) / 864e5) || 1);
    const question =
      `I'm looking for a ${room.options[room.selectedIndex].text} at your ${hotel.value} hotel, ` +
      `checking in ${inDate.value} for ${nights} night${nights === 1 ? "" : "s"}, ` +
      `${adults} adult${adults === "1" ? "" : "s"}. Is it available, and what does it cost?`;
    if (window.conciergeAsk) window.conciergeAsk(question);
  });

  // The Sign in button leads to the signed-in sample app, when one is configured.
  fetch("/config")
    .then((r) => r.json())
    .then((cfg) => {
      if (cfg.my_meridian_url) {
        const a = document.getElementById("signin");
        a.href = cfg.my_meridian_url;
        a.hidden = false;
      }
    })
    .catch(() => {});

  load();
})();
