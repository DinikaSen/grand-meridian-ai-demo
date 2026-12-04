"""Configuration for My Meridian — the signed-in guest app.

The other sample app is anonymous. This one exists to show the opposite:
every call carries the identity of the guest sitting in front of it, and
what they can see and do follows from that identity rather than from the
application's own credentials.

## The credential that is deliberately absent

This app holds **no credential for the reservation system**. It holds an
OIDC client for ThunderID and a subscription key for its LLM proxy, and
that is all. When it calls the Stay MCP it forwards the guest's own access
token, and the gateway exchanges that for a downstream token scoped to that
guest.

That is the whole argument for putting a gateway in the path: compromise
this app and you get an OIDC client, not a key that reads every booking in
the chain.

## Why its own LLM proxy

`MY_MERIDIAN_LLM` is a separate proxy from the one the anonymous chat agent
uses, carrying `jwt-auth` rather than only `api-key-auth`. Token spend is
then attributed per guest instead of per application, which is the question
every enterprise asks about AI cost and almost no demo answers.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "on"}


def _opt(name: str) -> str | None:
    return (os.getenv(name, "") or "").strip() or None


# --- ThunderID (OIDC) ------------------------------------------------------
# The issuer is the bare base URL, not the token endpoint. Identity providers
# differ on this and getting it wrong produces 401s with nothing explaining
# why, because jwt-auth compares the token's `iss` against the configured
# value.
OIDC_ISSUER = os.getenv("OIDC_ISSUER", "").rstrip("/")
OIDC_CLIENT_ID = _opt("OIDC_CLIENT_ID")
OIDC_CLIENT_SECRET = _opt("OIDC_CLIENT_SECRET")
OIDC_REDIRECT_URI = os.getenv("OIDC_REDIRECT_URI", "http://localhost:8081/callback")
# `roles` is what mcp-authz keys off for the front-desk tools; without it the
# staff login looks exactly like a guest login and the demo's best beat is
# silently missing.
OIDC_SCOPES = os.getenv("OIDC_SCOPES", "openid profile email roles")

# --- MCP ------------------------------------------------------------------
MCP_STAY_URL = _opt("MCP_STAY_URL")

# --- LLM ------------------------------------------------------------------
LLM_BASE_URL = _opt("LLM_BASE_URL")
LLM_API_KEY = _opt("LLM_API_KEY")
LLM_API_KEY_HEADER = os.getenv("LLM_API_KEY_HEADER", "X-API-Key")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
# When the LLM proxy carries jwt-auth, the guest's token goes with the call
# so spend is attributed to them. Off until that policy is attached.
LLM_SEND_USER_TOKEN = _bool("LLM_SEND_USER_TOKEN", False)

SYSTEM_PROMPT = os.getenv(
    "SYSTEM_PROMPT",
    "You are My Meridian, the assistant for a signed-in My Meridian member. "
    "Use the tools to answer about their own bookings, loyalty and preferences. "
    "Never invent a booking, a confirmation code or a points balance — if a tool "
    "does not return it, say you don't have it. Be concise and warm.",
)

# --- Gateway controller, for the inspector's "policies attached" strip ------
# Optional, read-only, and the gateway ADMIN login: see gateway_introspect.py.
GATEWAY_CONTROLLER_URL = _opt("GATEWAY_CONTROLLER_URL")
GATEWAY_CONTROLLER_USER = os.getenv("GATEWAY_CONTROLLER_USER", "admin")
GATEWAY_CONTROLLER_PASSWORD = _opt("GATEWAY_CONTROLLER_PASSWORD")

# The public hotel site, for the "Meridian Hotels" link back from this app.
HOTEL_SITE_URL = _opt("HOTEL_SITE_URL")

# For someone signed in with the front-desk role. The guest prompt tells the
# model it serves a member looking at their own stays, and with that prompt it
# refused a staff user's legitimate look-up before even trying the tool.
STAFF_SYSTEM_PROMPT = os.getenv(
    "STAFF_SYSTEM_PROMPT",
    "You are the Meridian Hotels front desk assistant, working for a signed-in member of "
    "hotel staff. Use the tools to look up any guest's booking by confirmation code, assign "
    "rooms, approve upgrades and add notes. Never invent a booking or a guest; if a tool "
    "does not return it, say so. Be concise.",
)

# --- App ------------------------------------------------------------------
PORT = int(os.getenv("PORT", "8081"))
# Signs the session cookie. Generated per process when unset, which means
# restarting logs everyone out — correct for a demo, wrong for anything real.
SESSION_SECRET = _opt("SESSION_SECRET")
SESSION_COOKIE = os.getenv("SESSION_COOKIE", "mymeridian_session")
# Set true only when served over HTTPS. Local dev is http://localhost, where
# a Secure cookie is silently dropped and login appears to do nothing.
COOKIE_SECURE = _bool("COOKIE_SECURE", False)

TLS_VERIFY = _bool("TLS_VERIFY", True)
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "60"))
MAX_TOOL_ITERATIONS = int(os.getenv("MAX_TOOL_ITERATIONS", "6"))
MAX_SESSION_MESSAGES = int(os.getenv("MAX_SESSION_MESSAGES", "40"))
MAX_TRACES = int(os.getenv("MAX_TRACES", "25"))

# Guardrails are the other app's story. Kept here so the inspector can render
# the same trace shape.
GUARDRAILS_DEFAULT_ON = True


def llm_base(guarded: bool = True) -> str | None:
    """Signature kept compatible with the shared llm module."""
    return LLM_BASE_URL


def toggle_available() -> bool:
    return False


def missing() -> list[str]:
    gaps = []
    if not OIDC_ISSUER:
        gaps.append("OIDC_ISSUER")
    if not OIDC_CLIENT_ID:
        gaps.append("OIDC_CLIENT_ID")
    if not OIDC_CLIENT_SECRET:
        gaps.append("OIDC_CLIENT_SECRET")
    if not MCP_STAY_URL:
        gaps.append("MCP_STAY_URL")
    if not LLM_BASE_URL:
        gaps.append("LLM_BASE_URL")
    if not LLM_API_KEY:
        gaps.append("LLM_API_KEY")
    return gaps
