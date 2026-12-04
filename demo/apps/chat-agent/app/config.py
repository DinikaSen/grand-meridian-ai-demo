"""Configuration, all from the environment. No secret has a default.

Runs locally against the deployed gateway: both the gateway (8443) and
ThunderID (8090) are publicly reachable, so there is nothing to stand up
first. Copy `.env.example` to `.env`, fill it in, and run.

## Two hops, authenticated differently

    MCP proxies  ->  OAuth2 client-credentials JWT from ThunderID, sent as
                     `Authorization: Bearer`. The gateway's `mcp-auth` policy
                     validates it against its configured key managers.
    LLM proxy    ->  a static subscription key, sent as `X-API-Key`.

They cannot be unified. The LLM proxy returns 401 without the key and ignores
a bearer token.

## The guardrail toggle

Two LLM proxies sit in front of the same provider: one with the guardrail
chain attached, one without. The toggle switches which URL this app calls.

That is deliberate. If the toggle changed the app's own behaviour — a
different system prompt, a client-side filter — the demo would be showing
off the app, not the gateway. Switching the endpoint means the only thing
that differs between "on" and "off" is the policy chain at the gateway, and
the inspector can show exactly that.

Set `LLM_BASE_URL_UNGUARDED` to the bare proxy and `LLM_BASE_URL_GUARDED` to
the one carrying the policies. If only one is set the toggle is hidden
rather than silently doing nothing.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

# .env.local wins over .env, so a developer's overrides are not committed.
load_dotenv(ROOT / ".env.local")
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "on"}


def _opt(name: str) -> str | None:
    """Unset and empty mean the same thing: an orchestrator often materialises
    an unset variable as an empty string."""
    return (os.getenv(name, "") or "").strip() or None


# --- Identity (ThunderID), for the MCP hop ---------------------------------
OAUTH_TOKEN_URL = os.getenv("OAUTH_TOKEN_URL", "")
OAUTH_CLIENT_ID = _opt("OAUTH_CLIENT_ID")
OAUTH_CLIENT_SECRET = _opt("OAUTH_CLIENT_SECRET")
# Optional: the gateway's mcp-auth policy may require scopes or pin an audience.
OAUTH_SCOPE = _opt("OAUTH_SCOPE")
# RFC 8707 resource indicator. The MCP spec tells clients to send it.
OAUTH_RESOURCE = _opt("OAUTH_RESOURCE")

# --- MCP proxies this agent calls ------------------------------------------
# Baked in, not discovered. The hub does publish an agent-readable catalogue,
# and pointing an external agent at it is its own demo beat — but a sample app
# that self-configures adds a dependency and a failure mode to the simple
# story, which is the one that has to work every time.
MCP_CONCIERGE_URL = _opt("MCP_CONCIERGE_URL")
MCP_RESERVATIONS_URL = _opt("MCP_RESERVATIONS_URL")

# --- LLM proxies -----------------------------------------------------------
# No /v1 segment: the gateway exposes <base>/chat/completions and <base>/models.
LLM_BASE_URL_UNGUARDED = _opt("LLM_BASE_URL_UNGUARDED")
LLM_BASE_URL_GUARDED = _opt("LLM_BASE_URL_GUARDED")
LLM_API_KEY = _opt("LLM_API_KEY")
# Each proxy is its own subscription in the gateway, so each has its own key.
# LLM_API_KEY is the fallback for a deployment where one key covers both.
LLM_API_KEY_GUARDED = _opt("LLM_API_KEY_GUARDED")
LLM_API_KEY_UNGUARDED = _opt("LLM_API_KEY_UNGUARDED")
LLM_API_KEY_HEADER = os.getenv("LLM_API_KEY_HEADER", "X-API-Key")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")

# Which way the toggle starts. Guarded, so someone who opens the app and
# starts typing sees the product working rather than the product bypassed.
GUARDRAILS_DEFAULT_ON = _bool("GUARDRAILS_DEFAULT_ON", True)

# --- Behaviour -------------------------------------------------------------
# The app's own system prompt says nothing about hotels, on purpose. Any
# mention of them ("on the Meridian Hotels website") is enough for the model
# to refuse off-topic questions by itself, and then the guardrails-off side
# looks exactly like the guardrails-on side. Keeping the assistant on the
# subject is the gateway's job: the prompt-decorator policy on the guarded
# proxy injects that rule, and the toggle is what shows it.
FALLBACK_SYSTEM_PROMPT = os.getenv(
    "FALLBACK_SYSTEM_PROMPT",
    "You are a helpful assistant. Use the tools available to you when they "
    "help answer the question, rather than guessing. Be concise.",
)
# Sent even when guardrails are on, so you can demonstrate that the gateway's
# injected prompt survives an application trying to override it.
SEND_APP_SYSTEM_PROMPT = _bool("SEND_APP_SYSTEM_PROMPT", True)

# --- Gateway controller, for the inspector's "policies attached" strip ------
# Optional, read-only, and an admin credential: see gateway_introspect.py.
GATEWAY_CONTROLLER_URL = _opt("GATEWAY_CONTROLLER_URL")
GATEWAY_CONTROLLER_USER = os.getenv("GATEWAY_CONTROLLER_USER", "admin")
GATEWAY_CONTROLLER_PASSWORD = _opt("GATEWAY_CONTROLLER_PASSWORD")

# Where the landing page's "Sign in" button goes: the signed-in sample app.
# Unset hides the button rather than leaving a dead control on the page.
MY_MERIDIAN_URL = _opt("MY_MERIDIAN_URL")

PORT = int(os.getenv("PORT", "8080"))
TLS_VERIFY = _bool("TLS_VERIFY", True)
MAX_TOOL_ITERATIONS = int(os.getenv("MAX_TOOL_ITERATIONS", "6"))
MAX_SESSION_MESSAGES = int(os.getenv("MAX_SESSION_MESSAGES", "40"))
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "60"))
MAX_TRACES = int(os.getenv("MAX_TRACES", "25"))


def oauth_configured() -> bool:
    """Is there an OAuth client for the MCP hop?

    Optional on purpose. A proxy without `mcp-auth` attached accepts anonymous
    calls, and the app must work before and after that policy is added.
    """
    return bool(OAUTH_TOKEN_URL and OAUTH_CLIENT_ID and OAUTH_CLIENT_SECRET)


def mcp_servers() -> dict[str, str]:
    """The MCP proxies that are configured, by label."""
    out = {}
    if MCP_CONCIERGE_URL:
        out["concierge"] = MCP_CONCIERGE_URL
    if MCP_RESERVATIONS_URL:
        out["reservations"] = MCP_RESERVATIONS_URL
    return out


def llm_base(guarded: bool) -> str | None:
    """The LLM proxy for this turn. Falls back to whichever is configured."""
    if guarded:
        return LLM_BASE_URL_GUARDED or LLM_BASE_URL_UNGUARDED
    return LLM_BASE_URL_UNGUARDED or LLM_BASE_URL_GUARDED


def llm_key(guarded: bool) -> str | None:
    """The subscription key for the proxy llm_base(guarded) returns."""
    if guarded:
        return LLM_API_KEY_GUARDED or LLM_API_KEY or LLM_API_KEY_UNGUARDED
    return LLM_API_KEY_UNGUARDED or LLM_API_KEY or LLM_API_KEY_GUARDED


def toggle_available() -> bool:
    """Both proxies configured, so flipping the toggle actually changes something."""
    return bool(LLM_BASE_URL_GUARDED and LLM_BASE_URL_UNGUARDED)


def missing() -> list[str]:
    """Config the app cannot run without.

    Reported by /health rather than raised at import, so the container starts
    and tells you what is wrong instead of crash-looping with the reason in a
    log nobody is tailing yet.
    """
    gaps = []
    if not (LLM_BASE_URL_GUARDED or LLM_BASE_URL_UNGUARDED):
        gaps.append("LLM_BASE_URL_GUARDED or LLM_BASE_URL_UNGUARDED")
    if not (LLM_API_KEY or LLM_API_KEY_GUARDED or LLM_API_KEY_UNGUARDED):
        gaps.append("LLM_API_KEY (or LLM_API_KEY_GUARDED / LLM_API_KEY_UNGUARDED)")
    # OAuth is only required once some of it is set: a half-filled client is a
    # mistake, an empty one means the proxies are still anonymous.
    partial = [n for n, v in (
        ("OAUTH_TOKEN_URL", OAUTH_TOKEN_URL),
        ("OAUTH_CLIENT_ID", OAUTH_CLIENT_ID),
        ("OAUTH_CLIENT_SECRET", OAUTH_CLIENT_SECRET),
    ) if not v]
    if partial and len(partial) < 3:
        gaps.extend(partial)
    return gaps
