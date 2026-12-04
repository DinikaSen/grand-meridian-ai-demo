"""My Meridian — FastAPI service: OIDC login, chat, inspector, diagnostics."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import Cookie, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, config, gateway_introspect, llm, mcp_client, oidc

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s %(message)s"
)
log = logging.getLogger("mymeridian.app")

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
PROMPTS_FILE = ROOT / "prompts.json"

LOCKS: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

app = FastAPI(title="My Meridian")


@app.middleware("http")
async def no_cache_ui(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path in ("/", "/demo"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


def _require(sid: str | None) -> dict[str, Any]:
    s = oidc.get(sid)
    if not s:
        # 401 rather than a redirect: the browser calls these with fetch, and
        # a redirect to the IdP inside a fetch fails in a way that looks like
        # a network error rather than a logged-out session.
        raise HTTPException(status_code=401, detail="not signed in")
    return s


# --------------------------------------------------------------------------
# Login
# --------------------------------------------------------------------------


@app.get("/login")
async def login():
    try:
        return RedirectResponse(oidc.begin(), status_code=302)
    except oidc.LoginError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/callback")
async def callback(
    response: Response,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    if error:
        return RedirectResponse(f"/?error={error}&detail={error_description or ''}", 302)
    if not (code and state):
        return RedirectResponse("/?error=missing_code", 302)

    try:
        sid = await oidc.complete(code, state)
    except oidc.LoginError as exc:
        log.error("login failed: %s", exc)
        return RedirectResponse(f"/?error=login_failed&detail={exc}", 302)

    r = RedirectResponse("/", 302)
    r.set_cookie(
        config.SESSION_COOKIE,
        sid,
        httponly=True,
        samesite="lax",
        secure=config.COOKIE_SECURE,
        max_age=3600,
        path="/",
    )
    return r


@app.post("/logout")
async def logout(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    oidc.end(session)
    r = Response(status_code=204)
    r.delete_cookie(config.SESSION_COOKIE, path="/")
    return r


@app.get("/me")
async def me(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    s = oidc.get(session)
    if not s:
        return {"signed_in": False}
    return {"signed_in": True, **oidc.public_view(s)}


# --------------------------------------------------------------------------
# Chat
# --------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str


@app.post("/chat")
async def chat(
    req: ChatRequest,
    session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE),
):
    s = _require(session)
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message is empty")

    async with LOCKS[s["sid"]]:
        reply, trace = await agent.run_turn(s, req.message)
        traces = s.setdefault("traces", [])
        traces.append(trace)
        del traces[: max(0, len(traces) - config.MAX_TRACES)]

    return {
        "reply": reply,
        "trace_id": trace["id"],
        "outcome": trace["outcome"],
        "blocked": trace["blocked"],
        "tool_count": trace.get("tool_count", 0),
    }


@app.post("/reset")
async def reset(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    s = _require(session)
    s["history"] = []
    s["traces"] = []
    # Drop the cached tool list too, so a policy changed mid-demo takes effect
    # on the next question rather than up to two minutes later.
    s.pop("_tools", None)
    return {"ok": True}


@app.get("/traces")
async def traces(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    s = _require(session)
    return {"traces": s.get("traces", [])}


@app.get("/tools")
async def tools(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    """The tools this guest can see.

    Its own endpoint because it is the demo's sharpest moment: sign in as
    someone else, reload, and the list is different. No chat turn needed.
    """
    s = _require(session)
    items, error = await mcp_client.list_tools(s)
    return {
        "as_user": s["subject"],
        "roles": s.get("roles") or [],
        "count": len(items),
        "tools": [
            {"name": t["function"]["name"], "description": t["function"]["description"]}
            for t in items
        ],
        "error": error,
    }


async def _tool_json(s: dict[str, Any], name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    text, detail = await mcp_client.call_tool(s, name, args or {})
    if detail.get("error"):
        return {"error": "The Meridian Stay service could not be reached."}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"error": text[:200] or "unexpected response"}
    return data if isinstance(data, dict) else {"error": "unexpected response"}


@app.get("/api/account")
async def account(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    """What the account page shows: the guest's stays, points and preferences.

    Every call here goes to the Stay MCP proxy carrying this guest's own
    token, exactly as the assistant's tool calls do. The page is therefore
    evidence of the same thing the chat is: the answer depends on who is
    signed in, and this app holds nothing that could fetch anyone else's.
    """
    s = _require(session)
    tools, error = await mcp_client.list_tools(s)
    names = {t["function"]["name"] for t in tools}
    out: dict[str, Any] = {
        "tool_count": len(tools),
        "staff": "find_booking" in names and "get_my_bookings" not in names,
        "error": error,
    }
    if error:
        return out

    loyalty = await _tool_json(s, "get_my_loyalty") if "get_my_loyalty" in names else {}
    if loyalty.get("error"):
        # A member of staff, or someone the Stay service does not know.
        # The role claim says who is staff. Tool visibility cannot: until an
        # mcp-authz policy is attached, everyone is offered every tool.
        roles = " ".join(s.get("roles") or []).lower()
        out["kind"] = "staff" if ("front" in roles or "staff" in roles) else "unknown"
        out["message"] = loyalty["error"]
        return out

    out["kind"] = "guest"
    out["loyalty"] = loyalty
    out["bookings"] = (await _tool_json(s, "get_my_bookings", {"include_past": True})).get("bookings", [])
    out["preferences"] = (await _tool_json(s, "get_my_preferences")).get("preferences", {})
    return out


@app.get("/api/policies")
async def policies() -> dict[str, Any]:
    """Policies attached to the proxies this app calls, read from the gateway."""
    return await gateway_introspect.policies()


@app.get("/config")
async def ui_config() -> dict[str, Any]:
    return {
        "model": config.LLM_MODEL,
        "hotel_site_url": config.HOTEL_SITE_URL,
        "user_token_to_llm": config.LLM_SEND_USER_TOKEN,
    }


@app.get("/prompts")
async def prompts() -> dict[str, Any]:
    try:
        return {"prompts": json.loads(PROMPTS_FILE.read_text()).get("prompts", [])}
    except FileNotFoundError:
        return {"prompts": []}
    except json.JSONDecodeError as exc:
        return {"prompts": [], "error": f"prompts.json is not valid JSON: {exc}"}


# --------------------------------------------------------------------------
# Diagnostics
# --------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, Any]:
    gaps = config.missing()
    return {
        "ok": not gaps,
        "missing_config": gaps,
        "issuer": config.OIDC_ISSUER,
        "redirect_uri": config.OIDC_REDIRECT_URI,
        "mcp_stay": config.MCP_STAY_URL,
        "llm": config.LLM_BASE_URL,
        "user_token_to_llm": config.LLM_SEND_USER_TOKEN,
    }


@app.get("/diag")
async def diag(session: str | None = Cookie(default=None, alias=config.SESSION_COOKIE)):
    """Check the parts that do not need a login, then the parts that do."""
    out: dict[str, Any] = {"config": config.missing() or "ok"}

    try:
        async with __import__("httpx2").AsyncClient(
            verify=config.TLS_VERIFY, timeout=15
        ) as c:
            r = await c.get(f"{config.OIDC_ISSUER}/.well-known/openid-configuration")
        out["issuer_reachable"] = r.status_code == 200
    except Exception as exc:
        out["issuer_reachable"] = f"FAILED: {exc}"

    try:
        msg, trace = await llm.chat(
            [{"role": "user", "content": "Reply with exactly: ok"}], None
        )
        out["llm"] = {"ok": True, "ms": trace["ms"], "reply": (msg.get("content") or "")[:40]}
    except llm.LLMError as exc:
        out["llm"] = {"ok": False, "status": exc.detail.get("status"), "error": str(exc)[:200]}

    s = oidc.get(session)
    if not s:
        out["mcp"] = "sign in first — the Stay proxy needs a guest token"
    else:
        items, error = await mcp_client.list_tools(s)
        out["mcp"] = (
            {"ok": True, "as_user": s["subject"], "tools": len(items)}
            if not error
            else {"ok": False, "error": error}
        )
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
    """The presenter view: the chat beside what the gateway did, and as whom."""
    return FileResponse(WEB_DIR / "demo.html")
