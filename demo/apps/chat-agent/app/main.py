"""FastAPI service: the chat UI, the inspector, and diagnostics.

Conversation state and traces are in memory, keyed by session. Fine for one
container, which is what this is. Restarting mid-demo loses the history and
nothing else.

The inspector is a panel in this app rather than a separate service. It
needs to show what happened on the turn you just sent, and splitting it out
would mean a second thing to start, a second thing to break, and a lag
between asking and seeing. It is also served standalone at /inspector for
when it is the thing being shown.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, config, gateway_introspect, llm, mcp_client
from .auth import TokenError, tokens

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s"
)
log = logging.getLogger("meridian.app")

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
PROMPTS_FILE = ROOT / "prompts.json"

SESSIONS: dict[str, list[dict[str, Any]]] = defaultdict(list)
SESSION_LOCKS: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
TRACES: dict[str, list[dict[str, Any]]] = defaultdict(list)

app = FastAPI(title="Meridian Hotels assistant")


@app.middleware("http")
async def no_cache_ui(request, call_next):
    """Make the browser revalidate the UI every load.

    Without this a redeploy updates index.html but the browser keeps serving
    the previous app.js from cache, which shows stale behaviour long after
    the code producing it is gone. ETags still allow a 304.
    """
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path in ("/", "/demo", "/inspector"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


class ChatRequest(BaseModel):
    message: str
    session_id: str
    guardrails: bool | None = None


class ChatResponse(BaseModel):
    reply: str
    trace_id: str
    outcome: str
    blocked: bool
    guardrails: bool


# --------------------------------------------------------------------------
# Chat
# --------------------------------------------------------------------------


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message is empty")

    guarded = config.GUARDRAILS_DEFAULT_ON if req.guardrails is None else bool(req.guardrails)

    # One turn at a time per session: two in flight would interleave into the
    # same history list and produce a conversation neither of them asked for.
    # The guarded and the open proxy each get their own conversation history.
    # With one shared history, flipping the toggle mid-conversation changed
    # almost nothing: the model had already refused (or obeyed) earlier in the
    # thread and stayed consistent with its own previous replies, whichever
    # proxy the next request went through. Separate histories mean a turn sent
    # with guardrails off is answered as if guardrails had never been on,
    # which is what the toggle is there to show.
    history_key = f"{req.session_id}|{'guarded' if guarded else 'open'}"

    async with SESSION_LOCKS[req.session_id]:
        history = SESSIONS[history_key]
        reply, history, trace = await agent.run_turn(req.message, history, guarded)
        SESSIONS[history_key] = history

        traces = TRACES[req.session_id]
        traces.append(trace)
        del traces[: max(0, len(traces) - config.MAX_TRACES)]

    return ChatResponse(
        reply=reply,
        trace_id=trace["id"],
        outcome=trace["outcome"],
        blocked=trace["blocked"],
        guardrails=guarded,
    )


@app.post("/reset")
async def reset(session_id: str) -> dict[str, Any]:
    """Clear a session. Between demos, so the next one starts clean."""
    for mode in ("guarded", "open"):
        SESSIONS.pop(f"{session_id}|{mode}", None)
    TRACES.pop(session_id, None)
    return {"ok": True}


# --------------------------------------------------------------------------
# Inspector
# --------------------------------------------------------------------------


@app.get("/traces")
async def traces(session_id: str, since: str | None = None) -> dict[str, Any]:
    """Traces for a session, newest last. `since` returns only later ones."""
    items = TRACES.get(session_id, [])
    if since:
        for i, t in enumerate(items):
            if t["id"] == since:
                items = items[i + 1 :]
                break
    return {"traces": items, "count": len(items)}


@app.get("/traces/{trace_id}")
async def trace_detail(trace_id: str) -> dict[str, Any]:
    for items in TRACES.values():
        for t in items:
            if t["id"] == trace_id:
                return t
    raise HTTPException(status_code=404, detail="no such trace")


# --------------------------------------------------------------------------
# Demo surface
# --------------------------------------------------------------------------


@app.get("/prompts")
async def prompts() -> dict[str, Any]:
    """The canned prompts, read from disk each time.

    Deliberately not cached: someone can edit prompts.json between questions
    and refresh, which is how a demo gets tailored to the room it is in.
    """
    try:
        data = json.loads(PROMPTS_FILE.read_text())
    except FileNotFoundError:
        return {"prompts": [], "error": "prompts.json not found"}
    except json.JSONDecodeError as exc:
        return {"prompts": [], "error": f"prompts.json is not valid JSON: {exc}"}
    return {"prompts": data.get("prompts", [])}


@app.get("/config")
async def ui_config() -> dict[str, Any]:
    """What the UI needs to render itself honestly.

    `toggle_available` matters: with only one proxy configured the switch
    would move and change nothing, which is worse than not offering it.
    """
    return {
        "toggle_available": config.toggle_available(),
        "guardrails_default": config.GUARDRAILS_DEFAULT_ON,
        "model": config.LLM_MODEL,
        "mcp_servers": list(config.mcp_servers().keys()),
        "llm_guarded": config.LLM_BASE_URL_GUARDED,
        "llm_unguarded": config.LLM_BASE_URL_UNGUARDED,
        "my_meridian_url": config.MY_MERIDIAN_URL,
    }


# --------------------------------------------------------------------------
# Landing page data
# --------------------------------------------------------------------------

_properties_cache: tuple[float, list[dict[str, Any]]] | None = None
PROPERTIES_TTL_SECONDS = 300


@app.get("/api/properties")
async def properties() -> dict[str, Any]:
    """The hotel grid on the landing page, live from the Concierge MCP proxy.

    Fetched through the gateway like every other tool call, so the page itself
    is evidence the MCP path works. Cached briefly: a landing page should not
    cost a gateway round trip on every refresh.
    """
    global _properties_cache
    import time as _time

    if _properties_cache and _time.time() - _properties_cache[0] < PROPERTIES_TTL_SECONDS:
        return {"properties": _properties_cache[1], "cached": True}

    text, detail = await mcp_client.call_tool("list_properties", {})
    if detail.get("error"):
        return {"properties": [], "error": "The hotel directory is unavailable right now."}
    try:
        items = json.loads(text).get("properties", [])
    except (json.JSONDecodeError, AttributeError):
        return {"properties": [], "error": "The hotel directory returned something unexpected."}

    if items:
        _properties_cache = (_time.time(), items)
    return {"properties": items, "cached": False}


@app.get("/api/policies")
async def policies() -> dict[str, Any]:
    """Policies attached to the proxies this app calls, read from the gateway."""
    return await gateway_introspect.policies()


@app.get("/api/status")
async def status() -> dict[str, Any]:
    """Cheap readiness for the widget header.

    Deliberately not /diag: that runs a real completion through each LLM
    proxy, and a page load should not spend tokens.
    """
    tools = await mcp_client.list_tools()
    return {
        "ok": not config.missing(),
        "missing_config": config.missing(),
        "tools": len(tools),
        "mcp_unreachable": sorted(mcp_client.server_errors().keys()),
        "toggle_available": config.toggle_available(),
    }


# --------------------------------------------------------------------------
# Diagnostics
# --------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, Any]:
    gaps = config.missing()
    return {
        "ok": not gaps,
        "missing_config": gaps,
        "mcp_servers": config.mcp_servers(),
        "toggle_available": config.toggle_available(),
    }


@app.get("/diag")
async def diag() -> dict[str, Any]:
    """Prove both credential paths before putting this in front of anyone.

    Mints a token, lists tools from every MCP proxy, and runs one completion
    through each LLM proxy. Everything a demo needs, checked in one call.
    """
    out: dict[str, Any] = {"token": None, "mcp": {}, "llm": {}}

    if not config.oauth_configured():
        # Not a failure. Until `mcp-auth` is attached the proxies accept
        # anonymous calls, and reporting that as FAILED sends whoever is
        # checking off hunting a problem that does not exist.
        out["token"] = "not configured (MCP proxies are anonymous)"
    else:
        try:
            await tokens.get(scope=config.OAUTH_SCOPE, resource=config.OAUTH_RESOURCE)
            out["token"] = "ok"
        except TokenError as exc:
            out["token"] = f"FAILED: {exc}"

    for label, url in config.mcp_servers().items():
        try:
            result = await mcp_client._with_retry(url, lambda s: s.list_tools())
            out["mcp"][label] = {"ok": True, "tools": [t.name for t in result.tools]}
        except Exception as exc:
            out["mcp"][label] = {"ok": False, "error": str(exc)[:300]}

    for label, guarded in (("guarded", True), ("unguarded", False)):
        base = config.llm_base(guarded)
        if not base:
            out["llm"][label] = {"ok": False, "error": "not configured"}
            continue
        if label == "unguarded" and base == config.llm_base(True) and not config.toggle_available():
            out["llm"][label] = {"ok": False, "error": "same proxy as guarded"}
            continue
        try:
            msg, trace = await llm.chat(
                [{"role": "user", "content": "Reply with the single word: ok"}], None, guarded
            )
            out["llm"][label] = {
                "ok": True,
                "url": trace["url"],
                "ms": trace["ms"],
                "reply": (msg.get("content") or "")[:80],
            }
        except llm.LLMError as exc:
            out["llm"][label] = {
                "ok": False,
                "url": base,
                "status": exc.detail.get("status"),
                "error": str(exc)[:200],
            }

    return out


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------

if WEB_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/demo")
async def demo() -> FileResponse:
    """The presenter view: the guest's chat beside what the gateway did."""
    return FileResponse(WEB_DIR / "demo.html")


@app.get("/inspector")
async def inspector() -> FileResponse:
    """The inspector on its own, for a second screen."""
    return FileResponse(WEB_DIR / "inspector.html")
