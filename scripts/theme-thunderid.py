#!/usr/bin/env python3
"""Give ThunderID's sign-in page the Meridian Hotels look. Safe to run again.

    THUNDERID_URL=https://<idp-host>:8090 \\
    THUNDERID_CLIENT_ID=... THUNDERID_CLIENT_SECRET=... python3 scripts/theme-thunderid.py

Finds (or creates) the theme with handle `meridian`, sets the hotel site's
colours and shapes on it, and assigns it to the "My Meridian Web" sign-in
application — so signing in from the hotel site lands on a page that looks
like the same site, not on an identity product's default screen.

The palette is the one the sample apps use: a navy #1B2B4B page behind a
white sign-in card, gold #C9A84C accents, squared corners. Headings ask for Playfair Display and fall back to
Georgia: the sign-in page's content security policy only allows fonts served
by ThunderID itself, so a web font from elsewhere would not load.

A theme is a large generated document (every component's colours for light
and dark). This changes only the values below and leaves the rest as the
theme had them, starting from the built-in "Classic" theme if `meridian` does
not exist yet.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("THUNDERID_URL", "").rstrip("/")
CLIENT_ID = os.environ.get("THUNDERID_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("THUNDERID_CLIENT_SECRET", "")
SYSTEM_RESOURCE = os.environ.get("THUNDERID_SYSTEM_RESOURCE", "https://localhost:8090/mcp")
# Every application whose sign-in page a person sees: the My Meridian site and
# the shared client MCP tools such as Claude Code sign users in with.
APP_NAMES = [n.strip() for n in os.environ.get(
    "THEME_APP_NAMES", "My Meridian Web,Meridian MCP Tools").split(",") if n.strip()]

NAVY, BLUE, GOLD, INK, MUTED, LINE, SAND = "#1B2B4B", "#3A5A8C", "#C9A84C", "#1a1a1a", "#6b6b6b", "#E6E2D6", "#FBFAF6"
SERIF = "'Playfair Display', Georgia, 'Times New Roman', serif"


# The wordmark shown above the sign-in form, as an inline SVG. It has to be a
# data: URI: the page's content security policy only loads images from
# ThunderID itself or from data: URIs, so a logo hosted elsewhere would show
# as a broken image.
_LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="60" viewBox="0 0 300 60">'
    '<text x="150" y="30" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="19" '
    'font-weight="700" letter-spacing="3.4" fill="#1B2B4B">MERIDIAN HOTELS</text>'
    '<rect x="132" y="42" width="36" height="2" fill="#C9A84C"/>'
    '<text x="150" y="57" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-size="8.5" '
    'font-weight="600" letter-spacing="2.6" fill="#6b6b6b">MY MERIDIAN</text></svg>'
)
LOGO_URL = "data:image/svg+xml;base64," + base64.b64encode(_LOGO_SVG.encode()).decode()


def channel(hex_colour: str) -> str:
    h = hex_colour.lstrip("#")
    return " ".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4))


def colour(main: str, light: str, dark: str, contrast: str) -> dict:
    return {"main": main, "light": light, "dark": dark, "contrastText": contrast,
            "mainChannel": channel(main), "lightChannel": channel(light),
            "darkChannel": channel(dark), "contrastTextChannel": channel(contrast)}


def restyle(theme: dict) -> dict:
    t = copy.deepcopy(theme)
    t["defaultColorScheme"] = "light"
    # The hotel site is squared-off; ThunderID's default is a 24px pill.
    t.setdefault("shape", {})["borderRadius"] = 2

    p = t["colorSchemes"]["light"]["palette"]
    p["primary"] = colour(NAVY, BLUE, "#121d33", "#ffffff")
    p["secondary"] = colour(GOLD, "#d9bf78", "#a88a36", NAVY)
    # The page behind the sign-in card is the site's navy, so arriving here from
    # the hotel site feels like the same place; the card itself stays white.
    p.setdefault("background", {}).update(
        {"default": NAVY, "defaultChannel": channel(NAVY), "paper": "#ffffff", "paperChannel": "255 255 255"})
    p.setdefault("text", {}).update(
        {"primary": INK, "primaryChannel": channel(INK), "secondary": MUTED, "secondaryChannel": channel(MUTED)})
    p["divider"] = LINE
    p["dividerChannel"] = channel(LINE)

    # Keep the dark scheme usable if someone's browser asks for it: gold on navy.
    d = t["colorSchemes"].get("dark", {}).get("palette")
    if d:
        d["primary"] = colour(GOLD, "#d9bf78", "#a88a36", NAVY)
        d.setdefault("background", {}).update(
            {"default": "#121d33", "defaultChannel": channel("#121d33"), "paper": NAVY, "paperChannel": channel(NAVY)})

    ty = t.setdefault("typography", {})
    for h in ("h1", "h2", "h3", "h4", "h5", "h6"):
        ty.setdefault(h, {})["fontFamily"] = SERIF
        ty[h]["fontWeight"] = 600
    ty.setdefault("button", {}).update({"textTransform": "uppercase", "letterSpacing": "0.06em", "fontWeight": 600})
    return t


def tls() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats().get("x509_ca", 0) == 0:
        for candidate in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/cert.pem"):
            if candidate and os.path.exists(candidate):
                ctx.load_verify_locations(candidate)
                break
    return ctx


TLS = tls()


def call(method, path, token=None, body=None, form=None, basic=None):
    data, headers = None, {"Accept": "application/json"}
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if form is not None:
        data, headers["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if basic:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{basic[0]}:{basic[1]}".encode()).decode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw[:300]}


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    for name, value in (("THUNDERID_URL", BASE), ("THUNDERID_CLIENT_ID", CLIENT_ID), ("THUNDERID_CLIENT_SECRET", CLIENT_SECRET)):
        if not value:
            die(f"{name} is not set")
    status, tok = call("POST", "/oauth2/token", basic=(CLIENT_ID, CLIENT_SECRET),
                       form={"grant_type": "client_credentials", "scope": "system", "resource": SYSTEM_RESOURCE})
    if status != 200:
        die(f"could not get a token ({status}): {json.dumps(tok)[:200]}")
    token = tok["access_token"]

    status, listing = call("GET", "/design/themes?limit=30&offset=0", token)
    if status != 200:
        die(f"listing themes failed ({status})")
    by_handle = {t["handle"]: t["id"] for t in listing.get("themes", [])}

    print("== theme")
    if "meridian" in by_handle:
        theme_id = by_handle["meridian"]
        status, current = call("GET", f"/design/themes/{theme_id}", token)
        if status != 200:
            die(f"reading the theme failed ({status})")
        body = {"handle": "meridian", "displayName": "Meridian",
                "description": "Meridian Hotels: navy, gold and sand, squared corners.",
                "theme": restyle(current["theme"])}
        status, data = call("PUT", f"/design/themes/{theme_id}", token, body=body)
        if status not in (200, 204):
            die(f"updating the theme failed ({status}): {json.dumps(data)[:300]}")
        print(f"   updated  meridian ({theme_id})")
    else:
        base_id = by_handle.get("classic") or next(iter(by_handle.values()), None)
        if not base_id:
            die("no theme to start from")
        status, base = call("GET", f"/design/themes/{base_id}", token)
        body = {"handle": "meridian", "displayName": "Meridian",
                "description": "Meridian Hotels: navy, gold and sand, squared corners.",
                "theme": restyle(base["theme"])}
        status, data = call("POST", "/design/themes", token, body=body)
        if status not in (200, 201):
            die(f"creating the theme failed ({status}): {json.dumps(data)[:300]}")
        theme_id = data["id"]
        print(f"   created  meridian ({theme_id})")

    print("== applications")
    status, apps = call("GET", "/applications?limit=100", token)
    for name in APP_NAMES:
        app = next((a for a in apps.get("applications", []) if a.get("name") == name), None)
        if not app:
            print(f"   {name} does not exist yet; run seed-thunderid.py first, then this again")
            continue
        status, full = call("GET", f"/applications/{app['id']}", token)
        if full.get("themeId") == theme_id and full.get("logoUrl") == LOGO_URL:
            print(f"   exists   {name} already uses the theme and logo")
            continue
        full["themeId"] = theme_id
        full["logoUrl"] = LOGO_URL
        status, data = call("PUT", f"/applications/{app['id']}", token, body=full)
        if status not in (200, 204):
            die(f"assigning the theme to {name} failed ({status}): {json.dumps(data)[:300]}")
        print(f"   assigned {name} -> meridian theme and logo")
    print("\nok")


if __name__ == "__main__":
    main()
