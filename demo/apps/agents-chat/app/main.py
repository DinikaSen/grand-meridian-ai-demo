"""The Meridian Hotels site that talks to the agents on Agent Manager.

A web app, not an agent. It serves the same pages as the AI Gateway chat app
(demo/apps/chat-agent) — the hotel site with its concierge widget, and the
presenter view at /demo — and makes the one backend call they need: the
browser posts each message here, and this app calls an agent.

Each page talks to a different agent, because each shows a different thing:
the hotel site's chat window talks to the Guest Assistant (guardrails on an
agent's LLM traffic), and /demo talks to the Concierge Agent (agent identity,
tool access by role, and the hand-over to the Booking Agent).

The agents require a ThunderID token on their endpoints. This app is an
application registered in the Agent Manager environment's ThunderID; it signs
in with its client ID and secret (client credentials) and presents the token.
No API key exists anywhere, and the browser never sees a credential.

This app forwards; it does not route, read or change the conversation. What
the agent does with a message — including handing a booking to the Booking
Agent — happens on Agent Manager. The agent reports the calls it made with
each reply, and /demo shows them beside the chat, with this app's own two
calls (the token and the request to the agent) at the top.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("agents-chat")

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PROMPTS_FILE = ROOT / "prompts.json"
SETUP_FILE = ROOT / "setup.json"
PROPERTIES_FILE = ROOT / "properties.json"

# Public address the agents are served under, e.g.
# https://default-default.agents.<domain>. The Concierge Agent is <base>/<name>/chat.
AGENTS_BASE = os.environ.get("AGENTS_BASE", "").rstrip("/")
CONCIERGE = os.environ.get("CONCIERGE_AGENT", "concierge-agent")
ASSISTANT = os.environ.get("ASSISTANT_AGENT", "guest-assistant")
# What a page may ask for in `agent`, and who that is: (Agent Manager name, display name).
AGENTS = {"concierge": (CONCIERGE, "Concierge Agent"), "assistant": (ASSISTANT, "Guest Assistant")}
ACTOR = "Web app"
MAX_TRACES = 50

# Refresh this long before the token's stated expiry, so one is never sent
# that expires in flight.
TOKEN_REFRESH_SKEW_S = 60

_token: str | None = None
_token_expires_at = 0.0
_token_lock = threading.Lock()

# session id -> traces, oldest first. In memory: a restart clears them.
TRACES: dict[str, list[dict[str, Any]]] = defaultdict(list)
# session id -> how many times it has been reset. The agent keeps each
# conversation under the session id it is given, so a reset moves to a new one.
GENERATION: dict[str, int] = defaultdict(int)


def _claims(token: str | None) -> dict[str, Any]:
    """A few claims of the access token, for the activity view. Never the token."""
    if not token or token.count(".") != 2:
        return {}
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        return {}
    scope = claims.get("scope")
    return {
        "client": claims.get("client_id") or claims.get("azp") or claims.get("sub"),
        "audience": claims.get("aud"),
        "scopes": scope.split() if isinstance(scope, str) else (scope or []),
        "issuer": claims.get("iss"),
        "claims": claims,
    }


# Headers whose value is a credential. The name is shown, the value is not.
SECRET_HEADERS = {"authorization", "proxy-authorization", "api-key", "x-api-key", "cookie", "set-cookie"}


def _headers(headers: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in headers.items():
        if name.lower() in SECRET_HEADERS:
            scheme = value.split(" ", 1)[0] if " " in value else ""
            out[name] = f"{scheme} ••••••••  (masked)".strip()
        else:
            out[name] = value
    return out


def _exchange(resp: httpx.Response, response_body: Any) -> dict[str, Any]:
    """The request this app sent and the response it got, for the activity
    view. Taken from the HTTP client's own objects; only credentials are
    masked."""
    request = resp.request
    try:
        sent: Any = json.loads(request.content)
    except ValueError:
        sent = request.content.decode("utf-8", "replace")
    return {
        "method": request.method,
        "url": str(request.url),
        "status": resp.status_code,
        "reason": resp.reason_phrase,
        "http_version": resp.http_version,
        "request_headers": _headers(request.headers),
        "request_body": sent,
        "response_headers": _headers(resp.headers),
        "response_body": response_body,
        "notes": [],
    }


def _app_token(force: bool = False) -> tuple[str | None, dict[str, Any] | None]:
    """An access token for this application, cached until shortly before it
    expires, and an activity event if one was fetched just now. (None, None)
    when no client is configured, in which case the agent is called without a
    token — only useful against an agent with no endpoint security."""
    global _token, _token_expires_at
    client_id = os.environ.get("OAUTH_CLIENT_ID")
    client_secret = os.environ.get("OAUTH_CLIENT_SECRET")
    endpoint = os.environ.get("OAUTH_TOKEN_URL")
    if not (client_id and client_secret and endpoint):
        return None, None
    with _token_lock:
        if not force and _token and time.monotonic() < _token_expires_at:
            return _token, None
        started = time.perf_counter()
        resp = httpx.post(endpoint, auth=(client_id, client_secret), data={"grant_type": "client_credentials"}, timeout=20)
        event = {
            "actor": ACTOR,
            "kind": "token",
            "target": "ThunderID (Agent Manager environment)",
            "title": "client credentials",
            "status": "ok" if resp.status_code == 200 else "error",
            "http_status": resp.status_code,
            "ms": round((time.perf_counter() - started) * 1000),
            "detail": {"endpoint": endpoint},
        }
        resp.raise_for_status()
        body = resp.json()
        _token = body["access_token"]
        _token_expires_at = time.monotonic() + max(int(body.get("expires_in") or 300) - TOKEN_REFRESH_SKEW_S, 0)
        event["detail"].update(identity=_claims(_token), expires_in=body.get("expires_in"))
        return _token, event


app = FastAPI(title="Meridian Hotels Agents Chat")


@app.middleware("http")
async def no_stale_pages(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path in ("/", "/demo"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


class ChatRequest(BaseModel):
    message: str
    session_id: str
    guardrails: bool | None = None
    # Which agent the page talks to: "assistant" (the chat window) or
    # "concierge" (/demo). See AGENTS.
    agent: str | None = None


class ChatResponse(BaseModel):
    reply: str
    trace_id: str
    outcome: str
    blocked: bool
    guardrails: bool


def _outcome(events: list[dict[str, Any]], blocked: bool) -> str:
    """One word for the turn, for the badge under the reply."""
    if blocked:
        return "blocked"
    if any(e.get("kind") == "a2a" and e.get("status") == "ok" for e in events):
        return "handed_over"
    if any(e.get("status") == "denied" for e in events):
        return "denied"
    return "answered"


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message is empty")
    if not AGENTS_BASE:
        raise HTTPException(status_code=503, detail="AGENTS_BASE is not configured")
    guarded = True if req.guardrails is None else bool(req.guardrails)
    agent_name, agent_label = AGENTS.get(req.agent or "concierge", AGENTS["concierge"])
    url = f"{AGENTS_BASE}/{agent_name}/chat"
    agent_session = f"{req.session_id}.{GENERATION[req.session_id]}"
    trace: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "at": time.time(),
        "user_message": req.message,
        "guardrails": guarded,
        "events": [],
        "blocked": False,
        "outcome": "error",
    }
    started = time.perf_counter()
    reply = "I couldn't reach the concierge just then. Please try again in a moment."

    async def call(token: str | None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with httpx.AsyncClient(timeout=120) as client:
            return await client.post(
                url,
                json={"message": req.message, "session_id": agent_session, "context": {"guardrails": guarded}},
                headers=headers,
            )

    hop: dict[str, Any] = {
        "actor": ACTOR,
        "kind": "http",
        "target": agent_label,
        "title": "POST /chat",
        "at": int(time.time() * 1000),
        "status": "error",
        "detail": {"endpoint": url, "guardrails": "on" if guarded else "off"},
    }
    try:
        token, token_event = _app_token()
        if token_event:
            trace["events"].append(token_event)
        hop_started = time.perf_counter()
        resp = await call(token)
        if resp.status_code == 401 and token:
            # The gateway may reject a token before its stated expiry; get a
            # fresh one once and retry.
            token, token_event = _app_token(force=True)
            if token_event:
                trace["events"].append(token_event)
            resp = await call(token)
        hop.update(http_status=resp.status_code, ms=round((time.perf_counter() - hop_started) * 1000))
        hop["detail"]["identity"] = _claims(token)
        try:
            shown: Any = resp.json()
        except ValueError:
            shown = resp.text[:2000]
        if isinstance(shown, dict) and isinstance(shown.get("steps"), list):
            # The agent's calls are shown as rows of their own under this one.
            shown = {**shown, "steps": f"… {len(shown['steps'])} calls made by the agent, shown as the rows under this one …"}
        hop["wire"] = _exchange(resp, shown)
        if resp.status_code == 200:
            data = resp.json()
            reply = data.get("response") or reply
            trace["blocked"] = bool(data.get("blocked"))
            hop["status"] = "ok"
            # The agent's own calls happened inside this one.
            hop["children"] = data.get("steps") or []
            trace["outcome"] = _outcome(hop["children"], trace["blocked"])
        else:
            log.warning("%s answered %s", agent_name, resp.status_code)
            hop["status"] = "denied" if resp.status_code in (401, 403) else "error"
    except httpx.HTTPError as e:
        log.warning("call to %s failed: %s", agent_name, e)
        hop["detail"]["error"] = str(e)[:200]
    trace["events"].append(hop)

    trace["ms"] = round((time.perf_counter() - started) * 1000)
    trace["reply"] = reply
    traces = TRACES[req.session_id]
    traces.append(trace)
    del traces[: max(0, len(traces) - MAX_TRACES)]
    return ChatResponse(reply=reply, trace_id=trace["id"], outcome=trace["outcome"], blocked=trace["blocked"], guardrails=guarded)


@app.post("/reset")
async def reset(session_id: str) -> dict[str, Any]:
    """Start a session again: forget its activity here, and give the agent a
    new session id so it starts a new conversation too."""
    TRACES.pop(session_id, None)
    GENERATION[session_id] += 1
    return {"ok": True}


@app.get("/traces")
async def traces(session_id: str, since: str | None = None) -> dict[str, Any]:
    """Activity for a session, oldest first. `since` returns only later turns."""
    items = TRACES.get(session_id, [])
    if since:
        for i, t in enumerate(items):
            if t["id"] == since:
                items = items[i + 1 :]
                break
    return {"traces": items, "count": len(items)}


def _json_file(path: Path, key: str) -> dict[str, Any]:
    """Read from disk each time, so a file can be edited between questions."""
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {key: [], "error": f"{path.name} not found"}
    except json.JSONDecodeError as exc:
        return {key: [], "error": f"{path.name} is not valid JSON: {exc}"}


@app.get("/prompts")
async def prompts(page: str | None = None) -> dict[str, Any]:
    """The canned prompts for the demo. `page` returns only that page's:
    "site" for the chat window, "demo" for the activity view."""
    data = _json_file(PROMPTS_FILE, "prompts")
    items = [p for p in data.get("prompts", []) if not page or p.get("page") == page]
    return {"prompts": items, **({"error": data["error"]} if "error" in data else {})}


@app.get("/api/setup")
async def setup() -> dict[str, Any]:
    """How the agents are set up in Agent Manager: roles, scopes, guardrails.
    A description kept in setup.json, not read live from Agent Manager — this
    app holds no credentials that could read it."""
    return _json_file(SETUP_FILE, "agents")


@app.get("/api/properties")
async def properties() -> dict[str, Any]:
    """The hotel grid on the landing page. A saved copy of what the Concierge
    MCP server's list_properties returns; this app cannot call MCP servers."""
    return {"properties": _json_file(PROPERTIES_FILE, "properties").get("properties", []), "cached": True}


@app.get("/config")
async def ui_config() -> dict[str, Any]:
    return {
        "toggle_available": True,
        "guardrails_default": True,
        "model": os.environ.get("MODEL_LABEL", "gpt-4o"),
        "mcp_servers": ["Concierge MCP", "Reservations MCP"],
        # The two agents /demo shows. The chat window's Guest Assistant is separate.
        "agents": ["Concierge Agent", "Booking Agent"],
        "my_meridian_url": "",
    }


@app.get("/api/status")
async def status() -> dict[str, Any]:
    """Cheap readiness for the widget header. Does not call the agent."""
    configured = bool(AGENTS_BASE and os.environ.get("OAUTH_CLIENT_ID"))
    return {"ok": configured, "agents": 2, "missing_config": [] if configured else ["AGENTS_BASE or OAUTH_CLIENT_ID"]}


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "agents_base_configured": bool(AGENTS_BASE),
        "identity_configured": bool(os.environ.get("OAUTH_CLIENT_ID")),
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


@app.get("/demo")
async def demo() -> FileResponse:
    return FileResponse(WEB / "demo.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8082")))
