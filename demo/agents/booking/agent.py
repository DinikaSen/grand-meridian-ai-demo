"""Meridian Hotels booking agent — an A2A agent that creates room bookings.

Not guest-facing. The Concierge Agent hands a booking to this agent when its
own role does not let it create one. This agent's role in Agent Manager covers
the Reservations MCP server's `create_booking` tool; that is the one thing it
is for.

It is an A2A 1.0 server: it serves its own card at
/.well-known/agent-card.json and the two transports at /rpc (JSON-RPC) and
/rest (HTTP+JSON). Agent Manager's gateway publishes those under the agent's
address and rewrites the card so callers dial the gateway. The gateway also
checks the caller's ThunderID token before a request reaches this process.

One message in, one finished task out: the request is plain words ("Book a
Deluxe King at MER-LON for 2 nights from 2027-03-03 for ..."), and the reply is
the confirmation or what went wrong.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from typing import Any, Awaitable, Callable

import httpx
import requests
from a2a.helpers import new_data_part, new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.routes.rest_routes import create_rest_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types.a2a_pb2 import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from fastapi import FastAPI
from langchain_core.messages import AIMessage, HumanMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

import activity

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("booking")

ACTOR = "Booking Agent"
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o")
PORT = int(os.environ.get("PORT", "8000"))
RPC_PATH = "/rpc"
REST_PATH = "/rest"
PROTOCOL_VERSION = "1.0"
SKILL_CREATE_BOOKING = "create-booking"
LLM_TIMEOUT = httpx.Timeout(120, connect=10)

# Injected by Agent Manager when the Reservations MCP server is attached.
RESERVATIONS_URL_VAR = "MERIDIAN_RESERVATIONS_URL"

PROMPT = """You are the booking agent for Meridian Hotels. Other agents send you one booking
request at a time. You do not talk to guests.

A booking needs: the property code (MER-LON, MER-NYC, MER-SIN, MER-DXB or MER-CMB), the room
type, the check-in date (YYYY-MM-DD), the number of nights, and the guest's full name and
email. The number of guests is optional.

If anything required is missing, do not guess: reply with exactly which details are missing.
Otherwise call create_booking once with the details given. If it reports that the room is
not available, you may call search_availability to say what is open on that date, but do not
book something different from what was asked.

Reply in plain text with the outcome. For a successful booking give the confirmation code
exactly as returned, the hotel, room type, dates and total. For a failure say what went wrong.
Never invent a confirmation code."""

# Refresh this many seconds before the token's stated expiry, so a token
# never expires mid tool call. Also the assumed lifetime when the token
# endpoint omits expires_in.
TOKEN_REFRESH_SKEW_S = 60
DEFAULT_TOKEN_LIFETIME_S = 300


def _mint_mcp_token(mcp_server_url: str) -> tuple[str, int] | None:
    """Client-credentials grant against this agent's AgentID identity, scoped
    to mcp_server_url via RFC 8707's `resource` param. The token's scopes are
    filtered server-side to whatever roles are assigned to this agent's
    identity — a different agent hitting the same proxy can get a token with
    fewer scopes, which is the whole point of the demo.

    Returns (access_token, expires_in_seconds), or None (not raises) on any
    failure so a missing/misconfigured proxy degrades to "no MCP tools
    available" rather than crashing agent startup.
    """
    client_id = os.environ.get("AMP_AGENTID_CLIENT_ID")
    client_secret = os.environ.get("AMP_AGENTID_CLIENT_SECRET")
    token_endpoint = os.environ.get("AMP_AGENTID_TOKEN_ENDPOINT")
    scopes = os.environ.get("AMP_AGENTID_SCOPES", "")
    if not (client_id and client_secret and token_endpoint):
        log.warning("AgentID env vars not set — skipping MCP tool discovery")
        return None
    try:
        resp = requests.post(
            token_endpoint,
            auth=(client_id, client_secret),
            data={"grant_type": "client_credentials", "scope": scopes, "resource": mcp_server_url},
            timeout=30,
        )
        resp.raise_for_status()
        body = resp.json()
        return body["access_token"], int(body.get("expires_in") or DEFAULT_TOKEN_LIFETIME_S)
    except Exception as e:
        log.warning("failed to mint AgentID token for MCP proxy: %s", e)
        return None


class _AgentIDAuth(httpx.Auth):
    """Bearer auth for the MCP proxy that keeps its token fresh.

    The agent (and its MCP tools) is built once and cached for the life of
    the pod, so a token minted at startup used to be sent forever — once it
    expired, every tool call 401'd until the pod restarted. Instead, the
    token is cached until shortly before expiry and re-minted on demand, and
    a 401 forces one re-mint + retry in case the proxy rejected it early.
    A 401 that survives a fresh token is passed through untouched, so a real
    permission denial still reaches chat()'s ACCESS_DENIED_FALLBACK path.
    """

    def __init__(self, mcp_server_url: str, token: str, expires_in: int):
        self._url = mcp_server_url
        self._lock = threading.Lock()
        self._set(token, expires_in)

    def _set(self, token: str, expires_in: int) -> None:
        self._token = token
        self._expires_at = time.monotonic() + max(expires_in - TOKEN_REFRESH_SKEW_S, 0)

    def _current(self, force: bool = False) -> str:
        # Blocking (requests) by design — runs at most once per token
        # lifetime, and the async flow below calls it off the event loop.
        with self._lock:
            if force or time.monotonic() >= self._expires_at:
                minted = _mint_mcp_token(self._url)
                if minted is not None:
                    self._set(*minted)
                    log.info("refreshed AgentID token for MCP proxy (expires_in=%ss)", minted[1])
                # On failure keep the old token; the proxy's 401 surfaces as
                # an access denial rather than an opaque crash.
            return self._token

    def claims(self) -> dict[str, Any]:
        """Who the current token is for and which scopes it carries."""
        return activity.claims_summary(self._token)

    def sync_auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {self._current()}"
        response = yield request
        if response.status_code == 401:
            request.headers["Authorization"] = f"Bearer {self._current(force=True)}"
            yield request

    async def async_auth_flow(self, request):
        token = await asyncio.to_thread(self._current)
        request.headers["Authorization"] = f"Bearer {token}"
        response = yield request
        if response.status_code == 401:
            token = await asyncio.to_thread(self._current, True)
            request.headers["Authorization"] = f"Bearer {token}"
            yield request


def _find_http_status_error(exc: BaseException) -> httpx.HTTPStatusError | None:
    """A denied MCP tool call surfaces as httpx.HTTPStatusError, but anyio's
    task groups (inside the streamable-HTTP client) wrap it in a
    BaseExceptionGroup before it reaches here — search recursively."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            found = _find_http_status_error(sub)
            if found is not None:
                return found
    return None




def _governed(tool_: Any, auth: "_AgentIDAuth") -> Any:
    """Hand an MCP tool's result to the model as plain text, a refusal by the
    gateway as a statement the model can report, and record each call. See the
    same wrapper in the concierge agent for why."""
    inner = tool_.coroutine
    if inner is None:
        return tool_
    with_artifact = getattr(tool_, "response_format", "content") == "content_and_artifact"

    async def run(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        event = {
            "actor": ACTOR,
            "kind": "mcp",
            "target": "Reservations MCP",
            "title": tool_.name,
            "at": activity.now_ms(),
            "detail": {"arguments": kwargs, "identity": auth.claims()},
        }

        def done(status: str, http_status: int | None, **more: Any) -> None:
            event.update(status=status, http_status=http_status, ms=round((time.perf_counter() - started) * 1000))
            event["detail"].update(more)
            event["wire"] = activity.take_tool_call(tool_.name)
            activity.record(event)

        try:
            result = await inner(*args, **kwargs)
        except BaseException as e:
            denied = _find_http_status_error(e)
            if denied is None or denied.response.status_code not in (401, 403):
                done("error", denied.response.status_code if denied is not None else None, error=activity.preview(str(e), 200))
                raise
            code = denied.response.status_code
            log.warning("tool %s refused by the gateway (HTTP %s)", tool_.name, code)
            done("denied", code, reason="The scopes on this agent's token do not cover this tool.")
            text = f"REFUSED: the gateway did not allow this agent to call {tool_.name} (HTTP {code})."
            return (text, None) if with_artifact else text
        content, rest = (result[0], result[1:]) if isinstance(result, tuple) else (result, None)
        if isinstance(content, list):
            content = "\n".join(
                block.get("text", "") if isinstance(block, dict) else str(block) for block in content
            )
        done("ok", 200, result=activity.preview(content))
        return (content, *rest) if rest is not None else content

    tool_.coroutine = run
    return tool_


def _llm_config() -> dict[str, Any]:
    """The LLM provider attached in Agent Manager (its gateway expects the key
    in an `API-Key` header), or OpenAI directly for local development."""
    base_url = os.getenv("OPENAI_URL")
    if base_url:
        return {
            "base_url": base_url,
            "api_key": "unused",
            "default_headers": {"API-Key": os.getenv("OPENAI_API_KEY", ""), "Authorization": ""},
        }
    return {"api_key": os.getenv("OPENAI_API_KEY_DEFAULT")}


_agent = None
_agent_lock = asyncio.Lock()


async def _get_agent() -> Any:
    """The compiled agent, built on first use. Not cached if the Reservations
    tools could not be loaded, so it recovers once the MCP server does."""
    global _agent
    if _agent is not None:
        return _agent
    async with _agent_lock:
        if _agent is not None:
            return _agent
        tools: list[Any] = []
        url = os.environ.get(RESERVATIONS_URL_VAR, "").strip()
        minted = _mint_mcp_token(url) if url else None
        if minted:
            try:
                auth = _AgentIDAuth(url, *minted)
                client = MultiServerMCPClient(
                    {"meridian_reservations": {"url": url, "transport": "streamable_http", "auth": auth, "httpx_client_factory": activity.mcp_client_factory}}
                )
                tools = [_governed(t, auth) for t in await client.get_tools()]
            except Exception as e:
                log.warning("failed to fetch MCP tools from %s: %s", url, e)
        else:
            log.warning("%s not set or no token — the agent has no booking tool", RESERVATIONS_URL_VAR)
        log.info("agent tools loaded: %s", [t.name for t in tools])
        agent = create_react_agent(
            ChatOpenAI(model=OPENAI_MODEL, http_async_client=activity.capturing_client(timeout=LLM_TIMEOUT), **_llm_config()),
            tools=tools,
            prompt=PROMPT,
        )
        if tools:
            _agent = agent
        return agent


def _final_text(messages: list[Any]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content).strip()
    return ""


class BookingExecutor(AgentExecutor):
    """Runs one task: read the booking request, make the booking, publish the outcome."""

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        # The agent owns the task: publish it before touching its status.
        await event_queue.enqueue_event(new_task_from_user_message(context.message))
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        request = context.get_user_input().strip()
        if not request:
            await updater.reject(updater.new_agent_message([new_text_part("Send the booking request as the message text.")]))
            return
        await updater.start_work()
        started = time.perf_counter()
        log.info("task %s request: %s", context.task_id, request[:300])
        try:
            events = activity.start()
            agent = await _get_agent()
            result = await agent.ainvoke(
                {"messages": [HumanMessage(content=request)]},
                config={"callbacks": [activity.LLMTrace(ACTOR, "plain", events)]},
            )
            answer = _final_text(result["messages"]) or "The booking agent produced no answer."
        except Exception as exc:  # noqa: BLE001 - report any failure on the task
            log.exception("task %s failed", context.task_id)
            await updater.failed(updater.new_agent_message([new_text_part(f"The booking agent could not finish this task: {exc}")]))
            return
        await updater.add_artifact([new_text_part(answer)], name="booking-result.txt", last_chunk=True)
        # What this agent did to produce the answer, for a caller that wants to
        # show it. Calls and outcomes only; no tokens.
        await updater.add_artifact(
            [new_data_part({"events": events}, media_type="application/json")], name="activity.json", last_chunk=True
        )
        await updater.complete(updater.new_agent_message([new_text_part(answer)]))
        log.info("task %s done chars=%d elapsed_ms=%d", context.task_id, len(answer), int((time.perf_counter() - started) * 1000))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


def build_agent_card() -> AgentCard:
    """Who this agent is, how to reach it and what it can do. The addresses are
    this process's own; the gateway rewrites them to its own when it serves
    the card."""
    base_url = (os.getenv("AGENT_PUBLIC_BASE_URL") or f"http://localhost:{PORT}").rstrip("/")
    return AgentCard(
        name="Meridian Booking Agent",
        description=(
            "Creates room bookings at Meridian Hotels on behalf of other agents. "
            "Send one booking request in plain words; the reply is the confirmation or what went wrong."
        ),
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain", "application/json"],
        supported_interfaces=[
            AgentInterface(url=f"{base_url}{RPC_PATH}", protocol_binding="JSONRPC", protocol_version=PROTOCOL_VERSION),
            AgentInterface(url=f"{base_url}{REST_PATH}", protocol_binding="HTTP+JSON", protocol_version=PROTOCOL_VERSION),
        ],
        skills=[
            AgentSkill(
                id=SKILL_CREATE_BOOKING,
                name="Create a room booking",
                description=(
                    "Books a room at a Meridian hotel. Needs the property code, room type, check-in date, "
                    "number of nights, and the guest's full name and email."
                ),
                tags=["booking", "reservations", "hotel"],
                examples=[
                    "Book a Deluxe King at Meridian London Mayfair (MER-LON) for 2 nights from 2027-03-03 "
                    "for Alex Rivera, alex.rivera@example.com."
                ],
            )
        ],
    )


class DefaultProtocolVersion:
    """Stamp `A2A-Version: 1.0` on requests that arrive without one, for direct
    local calls. Behind Agent Manager's gateway a request without the header
    is rejected before it reaches this agent."""

    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Callable[[], Awaitable[dict[str, Any]]],
                       send: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        if scope["type"] == "http" and not any(k.lower() == b"a2a-version" and v for k, v in scope["headers"]):
            scope = {**scope, "headers": [*scope["headers"], (b"a2a-version", b"1.0")]}
        await self.app(scope, receive, send)


card = build_agent_card()
handler = DefaultRequestHandler(agent_executor=BookingExecutor(), task_store=InMemoryTaskStore(), agent_card=card)

app = FastAPI(title="Meridian Hotels Booking Agent")
app.add_middleware(DefaultProtocolVersion)
add_a2a_routes_to_fastapi(
    app,
    agent_card_routes=create_agent_card_routes(card),
    jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url=RPC_PATH),
    rest_routes=create_rest_routes(handler, path_prefix=REST_PATH),
)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "model": OPENAI_MODEL, "governed": bool(os.environ.get("OPENAI_URL"))}
