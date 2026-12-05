"""Meridian Hotels concierge agent — FastAPI service exposing POST /chat.

The guest-facing agent. Its role in Agent Manager lets it read: hotel
information, rooms, availability and prices. It may not create a booking. When
a guest asks for one it tries, is refused by the gateway, and hands the booking
to the Booking Agent over A2A (demo/agents/booking), which holds that role.

Implements the WSO2 Agent Manager standard chat interface:
  Request:  {message: string, session_id: string, context: JSON}
  Response: {response: string}  (plus guardrails and blocked, for the demo pages)

Conversation state is tracked server-side, keyed by session_id. The client
sends one user message per turn. Tool-calling runs through LangGraph's
prebuilt create_react_agent so each LLM call and tool call is a discrete
OTEL GenAI semconv span in Agent Manager's trace panel.
Defensive at every layer: rate limits, recursion-limit exhaustion, and
unhandled exceptions return a friendly fallback rather than 500-ing.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import threading
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any

import httpx
import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.errors import GraphRecursionError
from langgraph.prebuilt import create_react_agent
from openai import APIError, APIStatusError, RateLimitError
from pydantic import BaseModel

import activity
from system_prompt import SYSTEM_PROMPT

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("concierge")

OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o")
# Cap per-session message history to bound prompt size. A single turn can add
# 2-4 entries (user, optional AI tool_calls, tool results, final reply),
# so 40 covers ~10 turns comfortably.
MAX_SESSION_MESSAGES = 40
FRIENDLY_FALLBACK = (
    "I'm having trouble reaching our systems right now — could you try that again in a moment?"
)
# Surfaced when a tool call comes back 401/403 — i.e. this agent's identity
# isn't scoped for the action, not a transient outage. Distinct from
# FRIENDLY_FALLBACK so a permission gap doesn't read as "try again later".
ACCESS_DENIED_FALLBACK = (
    "I'm unable to facilitate this request. Please get in touch with the front desk for help."
)

# What the guest sees when a guardrail at the gateway stops the request before
# it reaches the model. Distinct from the two fallbacks above so that a policy
# doing its job never reads as an outage.
GUARDRAIL_REPLY = (
    "I can't help with that one — the request was stopped by a guardrail before it "
    "reached the model. Is there something about your stay at Meridian I can help with instead?"
)

# In-memory session store. Single-process scope. Multi-replica deploys would
# need Redis or whatever Agent Manager exposes for shared state.
SESSIONS: dict[str, list[BaseMessage]] = {}
# asyncio locks, not threading ones. The handler awaits the model and the tools
# while holding a session's lock; a thread lock taken again from the same event
# loop (a second message for a session whose first is still in flight, which
# happens whenever a caller times out and retries) would block the loop itself
# and hang every request to the agent until the pod restarts.
SESSION_LOCKS: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

# One compiled agent per LLM route ("guarded" / "plain"), sharing one set of
# tools. See _llm_routes().
_agents: dict[str, Any] | None = None
_agent_lock = asyncio.Lock()
# Tool-less agent served while MCP discovery is failing, and when to retry.
_degraded_agents: dict[str, Any] | None = None
_mcp_retry_at = 0.0
MCP_DISCOVERY_RETRY_S = 30

ACTOR = "Concierge Agent"

# Where the Booking Agent is served, e.g.
# https://default-default.agents.<domain>/booking-agent. It is an A2A agent:
# this is the address of its card, with /rpc under it. Unset means there is no
# one to hand a booking to.
BOOKING_AGENT_URL = os.environ.get("BOOKING_AGENT_URL", "").rstrip("/")
# Tools this deployment leaves out, by name. The Guest Assistant is this same
# code without booking: it sets EXCLUDE_TOOLS=create_booking and no
# BOOKING_AGENT_URL, so it neither tries to book nor hands a booking over.
EXCLUDE_TOOLS = {t.strip() for t in os.environ.get("EXCLUDE_TOOLS", "").split(",") if t.strip()}
BOOKING_AGENT_NAME = "Booking Agent"
LLM_TIMEOUT = httpx.Timeout(120, connect=10)

# The MCP proxies this agent uses, as (connection name, env var holding the
# proxy URL). Agent Manager injects each URL once the matching Tool
# Configuration is attached to the agent (see the guide "Configure agent MCP
# proxies"); the AMP_AGENTID_* variables are injected alongside automatically.
# Every piece of hotel data comes from these two servers — the agent has no
# data and no tools of its own.
MCP_PROXIES = [
    ("meridian_concierge", "MERIDIAN_CONCIERGE_URL"),
    ("meridian_reservations", "MERIDIAN_RESERVATIONS_URL"),
]
# What each is called in Agent Manager, for the activity shown on the chat page.
MCP_LABELS = {"meridian_concierge": "Concierge MCP", "meridian_reservations": "Reservations MCP"}


def _configured_proxies() -> list[tuple[str, str]]:
    """(connection name, url) for each proxy whose env var is set."""
    out = []
    for name, var in MCP_PROXIES:
        url = os.environ.get(var, "").strip()
        if url:
            out.append((name, url))
        else:
            log.warning("%s not set — %s tools unavailable", var, name)
    return out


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


def _governed(tool_: Any, server: str, auth: "_AgentIDAuth") -> Any:
    """Wrap an MCP tool so its result and its refusals reach the model in a
    form it can use, and so each call is recorded.

    Result as text. The MCP adapter returns a tool result as a list of content
    blocks ([{"type": "text", "text": ...}]). That is valid for the model, but
    the gateway's regex guardrail reads `$.messages[-1].content` and rejects
    anything that is not a string, so on the guarded route every turn that used
    a tool was stopped with "value at JSONPath is not a string or number".

    Refusal as a result. When this agent's role does not cover a tool, the
    gateway answers the call with 401/403. Left alone that surfaces as an
    exception and ends the turn. Returned to the model as a plain statement,
    it is something the agent can act on: it knows it was refused, and can
    hand the request to an agent that is allowed."""
    inner = tool_.coroutine
    if inner is None:
        return tool_
    with_artifact = getattr(tool_, "response_format", "content") == "content_and_artifact"

    async def run(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        event = {
            "actor": ACTOR,
            "kind": "mcp",
            "target": server,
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
        except BaseException as e:  # anyio wraps the HTTP error in an exception group
            denied = _find_http_status_error(e)
            if denied is None or denied.response.status_code not in (401, 403):
                done("error", denied.response.status_code if denied is not None else None, error=activity.preview(str(e), 200))
                raise
            code = denied.response.status_code
            log.warning("tool %s refused by the gateway (HTTP %s)", tool_.name, code)
            done("denied", code, reason="The scopes on this agent's token do not cover this tool.")
            text = (
                f"REFUSED: the gateway did not allow you to call {tool_.name} (HTTP {code}). "
                "Your role does not include this tool. Do not retry it."
            )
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


def _find_events(node: Any) -> list[dict[str, Any]]:
    """The activity another agent reported with its answer: a data part of the
    form {"events": [...]} somewhere in the A2A task."""
    if isinstance(node, dict):
        if isinstance(node.get("events"), list):
            return node["events"]
        for value in node.values():
            found = _find_events(value)
            if found:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_events(value)
            if found:
                return found
    return []


def _fold_events(node: Any, count: int) -> None:
    """Replace the {"events": [...]} data in a recorded A2A response with a
    note, in place. The events themselves are kept as the call's children."""
    if isinstance(node, dict):
        if isinstance(node.get("events"), list):
            node["events"] = f"… {count} calls made by the Booking Agent, shown as the rows under this one …"
            return
        for value in node.values():
            _fold_events(value, count)
    elif isinstance(node, list):
        for value in node:
            _fold_events(value, count)


def _own_token() -> str | None:
    """A token for this agent's own identity, with no resource: what it shows
    another agent to prove who is calling."""
    client_id = os.environ.get("AMP_AGENTID_CLIENT_ID")
    client_secret = os.environ.get("AMP_AGENTID_CLIENT_SECRET")
    token_endpoint = os.environ.get("AMP_AGENTID_TOKEN_ENDPOINT")
    if not (client_id and client_secret and token_endpoint):
        return None
    try:
        resp = requests.post(
            token_endpoint, auth=(client_id, client_secret), data={"grant_type": "client_credentials"}, timeout=30
        )
        resp.raise_for_status()
        return resp.json()["access_token"]
    except Exception as e:
        log.warning("failed to get a token for the agent's own identity: %s", e)
        return None


def _a2a_texts(node: Any) -> list[str]:
    """Every piece of text in an A2A result: the task's status message and its
    artifacts both carry parts of the form {"text": ...}."""
    found: list[str] = []
    if isinstance(node, dict):
        if isinstance(node.get("parts"), list):
            found += [p["text"] for p in node["parts"] if isinstance(p, dict) and isinstance(p.get("text"), str)]
        for value in node.values():
            found += _a2a_texts(value)
    elif isinstance(node, list):
        for value in node:
            found += _a2a_texts(value)
    return found


@tool
async def ask_booking_agent(request: str) -> str:
    """Hand a room booking to the Booking Agent, a separate agent that is
    allowed to create bookings. Use it when you cannot create the booking
    yourself. It replies with the confirmation or with what went wrong.

    Args:
        request: The booking request in plain words, written so that someone
            who has not seen this conversation can act on it. State the
            property code (e.g. MER-LON), the room type as the reservations
            tools name it, the check-in date (YYYY-MM-DD), the number of
            nights, the number of guests, and the guest's full name and email.
    """
    # Hand over only after this agent's own attempt was refused in this turn.
    # The prompt says so too, but a model that has guessed it will be refused
    # sometimes skips the attempt, and then nothing shows that the refusal is
    # real. This makes the order a rule rather than a habit.
    if not any(e.get("title") == "create_booking" and e.get("status") == "denied" for e in activity.current()):
        return (
            "Not yet: call create_booking yourself first. Hand the booking to the Booking Agent "
            "only if create_booking is refused."
        )
    # The message is the model's own words, sent as they are. That is how one
    # agent normally addresses another over A2A: the caller does not know the
    # other agent's tools or their arguments, only what it wants done.
    request = request.strip()
    if not request:
        return "Say what to book: write the booking request as the `request` argument."
    started = time.perf_counter()
    event: dict[str, Any] = {
        "actor": ACTOR,
        "kind": "a2a",
        "target": BOOKING_AGENT_NAME,
        "title": "SendMessage",
        "at": activity.now_ms(),
        "detail": {"request": request, "endpoint": f"{BOOKING_AGENT_URL}/rpc" if BOOKING_AGENT_URL else None},
    }

    def done(status: str, http_status: int | None, **more: Any) -> None:
        event.update(status=status, http_status=http_status, ms=round((time.perf_counter() - started) * 1000))
        event["detail"].update(more)
        activity.record(event)

    if not BOOKING_AGENT_URL:
        done("error", None, error="No Booking Agent address is configured.")
        return "There is no Booking Agent to hand this to."
    token = await asyncio.to_thread(_own_token)
    event["detail"]["identity"] = activity.claims_summary(token)
    headers = {"Content-Type": "application/json", "A2A-Version": "1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    # A2A 1.0 over JSON-RPC: one SendMessage, answered with the finished task.
    body = {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "SendMessage",
        "params": {"message": {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": request}]}},
    }
    try:
        async with httpx.AsyncClient(timeout=80) as client:
            resp = await client.post(f"{BOOKING_AGENT_URL}/rpc", json=body, headers=headers)
    except httpx.HTTPError as e:
        log.warning("could not reach the Booking Agent: %s", e)
        done("error", None, error=activity.preview(str(e), 200))
        return "The Booking Agent could not be reached."
    event["wire"] = activity.exchange(resp)
    if resp.status_code in (401, 403):
        log.warning("the Booking Agent's gateway refused this agent (HTTP %s)", resp.status_code)
        done("denied", resp.status_code, reason="The gateway did not accept this agent's token at the Booking Agent.")
        return f"REFUSED: you are not allowed to call the Booking Agent (HTTP {resp.status_code})."
    if resp.status_code != 200:
        done("error", resp.status_code)
        return f"The Booking Agent did not answer (HTTP {resp.status_code})."
    payload = resp.json()
    if "error" in payload:
        done("error", 200, error=activity.preview(payload["error"], 200))
        return f"The Booking Agent returned an error: {json.dumps(payload['error'])[:300]}"
    result = payload.get("result") or {}
    task = result.get("task") or result
    state = ((task.get("status") or {}).get("state") or "") if isinstance(task, dict) else ""
    # The answer is in the task's status message and artifacts; the history
    # would only echo the request back.
    answer = {k: v for k, v in task.items() if k != "history"} if isinstance(task, dict) else task
    texts = list(dict.fromkeys(_a2a_texts(answer)))
    reply = "\n".join(texts) or "The Booking Agent answered with no text."
    completed = state in ("TASK_STATE_COMPLETED", "completed")
    event["children"] = _find_events(answer)
    # The other agent's calls are shown as rows of their own, under this one.
    # In this call's response body they are replaced by a line saying so.
    _fold_events(event["wire"]["response_body"], len(event["children"]))
    done("ok" if completed else "error", 200, task_state=state, task_id=task.get("id") if isinstance(task, dict) else None, reply=activity.preview(reply))
    return reply


async def _get_mcp_tools() -> tuple[list[Any], bool]:
    """Fetch the tools of every configured MCP proxy, authenticated as this
    agent's identity. Returns (tools, complete). Never raises: a proxy that
    cannot be reached contributes no tools and makes `complete` False, so the
    agent still runs and discovery is retried later.

    Each proxy gets its own token, because the token is bound to one resource
    (RFC 8707) and its scopes are whatever this agent's roles grant there."""
    tools: list[Any] = []
    complete = True
    for name, url in _configured_proxies():
        minted = _mint_mcp_token(url)
        if not minted:
            complete = False
            continue
        try:
            # Each tool call opens its own MCP session through this connection
            # config, so the shared auth object is consulted (and refreshes the
            # token if needed) on every call, not just at discovery time.
            auth = _AgentIDAuth(url, *minted)
            client = MultiServerMCPClient({name: {"url": url, "transport": "streamable_http", "auth": auth, "httpx_client_factory": activity.mcp_client_factory}})
            found = [_governed(t, MCP_LABELS.get(name, name), auth) for t in await client.get_tools()]
            log.info("%s tools: %s", name, [t.name for t in found])
            tools += found
        except Exception as e:
            log.warning("failed to fetch MCP tools from %s: %s", url, e)
            complete = False
    return tools, complete


def _gateway_llm(url_var: str, key_var: str) -> dict[str, Any] | None:
    """ChatOpenAI settings for one LLM configuration attached to this agent in
    Agent Manager, or None if that configuration is not attached. Agent Manager
    injects a gateway URL and a key per configuration, under names chosen when
    it is attached. Its gateway expects the key in an `API-Key` header, not
    `Authorization: Bearer`.

    openai>=1.50 rejects an empty api_key before default_headers can override
    Authorization, so a sentinel is passed and Authorization is blanked: only
    API-Key reaches the wire."""
    base_url = os.getenv(url_var)
    if not base_url:
        return None
    return {
        "base_url": base_url,
        "api_key": "unused",
        "default_headers": {"API-Key": os.getenv(key_var, ""), "Authorization": ""},
    }


def _llm_routes() -> dict[str, dict[str, Any]]:
    """The two ways this agent can reach the model, by name.

    The same provider is attached to the agent twice in Agent Manager: once
    with guardrails on the attachment (OPENAI_GUARDED_*) and once without
    (OPENAI_*). Each chat request says which it wants, so the only difference
    between guardrails on and off is the policy chain at the gateway — the
    agent, its prompt, its tools and the model are the same.

    If only one is attached, both names use it. With neither, the agent calls
    OpenAI directly with OPENAI_API_KEY_DEFAULT (local development)."""
    plain = _gateway_llm("OPENAI_URL", "OPENAI_API_KEY")
    guarded = _gateway_llm("OPENAI_GUARDED_URL", "OPENAI_GUARDED_API_KEY")
    direct = {"api_key": os.getenv("OPENAI_API_KEY_DEFAULT")}
    return {"plain": plain or guarded or direct, "guarded": guarded or plain or direct}


def _debug_http_client():
    """When DUMP_LLM_PAYLOAD is truthy, return an httpx.Client that logs the raw
    response the gateway sends for /chat/completions *before* the OpenAI SDK
    parses it — this is where the `Unterminated string` JSONDecodeError fires.

    Reading the body inside a response event hook is safe: httpx caches the
    bytes, so the SDK still parses the same buffer (no stream consumption).
    We log the header-declared length vs the actual byte count, which pinpoints
    whether the gateway truncated the body or sent malformed JSON. Off by
    default so normal runs don't dump response content to the logs."""
    if not os.environ.get("DUMP_LLM_PAYLOAD"):
        return None

    import httpx

    def _log_response(response: httpx.Response) -> None:
        if "/chat/completions" not in str(response.url):
            return
        try:
            response.read()  # cached; SDK re-reads from the same buffer
            raw = response.content
        except Exception as e:
            # A truncated wire body surfaces here as RemoteProtocolError whose
            # message reports received-vs-expected bytes — itself diagnostic.
            log.warning("payload-dump read failed url=%s err=%s", response.url, e)
            return
        log.warning(
            "payload-dump status=%s content-type=%s header_len=%s actual_len=%d body=%r",
            response.status_code,
            response.headers.get("content-type"),
            response.headers.get("content-length"),
            len(raw),
            raw[:4000],
        )

    return httpx.Client(event_hooks={"response": [_log_response]}, timeout=60.0)


async def _get_agents() -> dict[str, Any]:
    """The compiled agents, one per LLM route. Lazy + cached so the module
    imports cleanly with no keys set (CI, linters, /health smoke tests), and so
    MCP tool discovery (a network call) happens once rather than per request.

    If an MCP proxy is configured but discovery fails (proxy or upstream down),
    the agents are served with whatever tools were found but NOT cached as
    final — discovery is retried at most every MCP_DISCOVERY_RETRY_S, so the
    agent recovers once the proxy does instead of running without its tools
    until the pod restarts."""
    global _agents, _degraded_agents, _mcp_retry_at
    if _agents is not None:
        return _agents
    async with _agent_lock:
        if _agents is not None:  # re-check: another request may have won the race
            return _agents
        if _degraded_agents is not None and time.monotonic() < _mcp_retry_at:
            return _degraded_agents
        all_tools, complete = await _get_mcp_tools()
        all_tools = [t for t in all_tools if t.name not in EXCLUDE_TOOLS]
        if BOOKING_AGENT_URL:
            all_tools = all_tools + [ask_booking_agent]
        log.info("agent tools loaded: %s", [t.name for t in all_tools])
        built = {}
        for route, cfg in _llm_routes().items():
            cfg = dict(cfg)
            if (client := _debug_http_client()) is not None:
                cfg["http_client"] = client
            # The async client is the one used; it records each model call for the
            # activity view (see activity.py).
            llm = ChatOpenAI(model=OPENAI_MODEL, http_async_client=activity.capturing_client(timeout=LLM_TIMEOUT), **cfg)
            built[route] = create_react_agent(llm, tools=all_tools, prompt=SYSTEM_PROMPT)
        if complete:
            _agents = built
            _degraded_agents = None
        else:
            log.warning("MCP tools unavailable; retrying discovery in %ss", MCP_DISCOVERY_RETRY_S)
            _degraded_agents = built
            _mcp_retry_at = time.monotonic() + MCP_DISCOVERY_RETRY_S
        return built


def _is_guardrail_block(e: APIStatusError) -> bool:
    """A guardrail refusing a request answers 4xx from the gateway instead of
    forwarding it. 401/403/404/429 mean something else is wrong (a key, a
    route, a rate limit) and must not be reported as a working guardrail."""
    return 400 <= e.status_code < 500 and e.status_code not in (401, 403, 404, 408, 429)


def _ready_payload() -> dict[str, Any]:
    """Single source of truth for /health and the startup log line. The
    `governed` flag makes the live LLM mode visible without reading the
    trace — useful for /health and as a startup signal in platform logs."""
    return {
        "ok": True,
        "model": OPENAI_MODEL,
        "governed": bool(os.environ.get("OPENAI_URL") or os.environ.get("OPENAI_GUARDED_URL")),
        "guardrail_route": bool(os.environ.get("OPENAI_GUARDED_URL")),
        "booking_agent": bool(BOOKING_AGENT_URL),
        "port": int(os.environ.get("PORT", "8000")),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Emit a recognizable startup line so callers can grep platform logs to
    confirm the agent is listening before invoking. Agent Manager's Workload
    schema does not expose readiness probes (verified against ComponentType
    `agent-api` and the available Traits), so this log line is the only
    in-band readiness signal during the cold-start window."""
    log.info("READY %s", json.dumps(_ready_payload()))
    yield


app = FastAPI(title="Meridian Hotels Concierge", lifespan=lifespan)
# CORS is for local dev only (widget on :5500 → agent on :8000). In Agent
# Manager deploys, the Envoy gateway in front handles CORS — this middleware
# is redundant on that path but harmless. Permissive defaults match the
# gateway's posture and the demo's no-auth scope.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    allow_credentials=False,
)


class ChatRequest(BaseModel):
    message: str
    session_id: str
    context: dict[str, Any] | None = None


class ChatResponse(BaseModel):
    response: str
    # Additive to the Agent Manager chat contract, for the demo pages: whether
    # this turn went through the guarded LLM route, and whether a guardrail
    # stopped it.
    guardrails: bool = True
    blocked: bool = False
    # What the agent did to answer, in order: model calls, tool calls and
    # hand-overs to other agents. See activity.py for the shape of each.
    steps: list[dict[str, Any]] = []


@app.get("/health")
def health() -> dict[str, Any]:
    return _ready_payload()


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


def _truncate(history: list[BaseMessage]) -> list[BaseMessage]:
    """Keep the most recent messages, but never start the slice on a
    ToolMessage (would be orphaned without its preceding AIMessage tool_calls
    and produce an invalid LangChain prompt)."""
    if len(history) <= MAX_SESSION_MESSAGES:
        return history
    cut = len(history) - MAX_SESSION_MESSAGES
    while cut < len(history) and isinstance(history[cut], ToolMessage):
        cut += 1
    return history[cut:]


def _final_text(messages: list[BaseMessage]) -> str:
    """Pull the last AIMessage content from the agent's returned message list."""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str):
                return content.strip()
            # content can be a list of content blocks for some providers; flatten.
            if isinstance(content, list):
                parts = [
                    block.get("text", "") if isinstance(block, dict) else str(block)
                    for block in content
                ]
                return "".join(parts).strip()
    return ""


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    started = time.perf_counter()

    if not req.message.strip():
        return ChatResponse(response="How can I help you today?")
    if not req.session_id:
        log.warning("empty session_id; conversation continuity disabled for this turn")

    sid = req.session_id or "_anonymous_"

    async with SESSION_LOCKS[sid]:
        history = SESSIONS.get(sid, [])

        # A multi-agent frontend (e.g. one agent for availability, another for
        # booking) hands a session off mid-conversation by resending the
        # transcript so far as context.history. Seed from it only the first
        # time *this* backend sees the session — its own SESSIONS store is
        # authoritative once that happens.
        if not history and req.context:
            seed = req.context.get("history")
            if isinstance(seed, list):
                for turn in seed:
                    if not isinstance(turn, dict):
                        continue
                    content = turn.get("content")
                    if not content:
                        continue
                    if turn.get("role") == "user":
                        history.append(HumanMessage(content=content))
                    elif turn.get("role") == "assistant":
                        history.append(AIMessage(content=content))
                if history:
                    log.info("session=%s seeded %d messages from context.history", sid, len(history))

        # Which LLM route this turn uses. On unless the caller says otherwise.
        guarded = True
        if req.context and "guardrails" in req.context:
            guarded = bool(req.context["guardrails"])
        blocked = False
        before_turn = history
        steps = activity.start()
        route = "guarded" if guarded else "plain"

        history = history + [HumanMessage(content=req.message)]

        if req.context:
            log.info("session=%s context keys=%s", sid, list(req.context.keys()))

        try:
            agent = (await _get_agents())["guarded" if guarded else "plain"]
            result = await agent.ainvoke(
                {"messages": history},
                config={
                    "configurable": {"thread_id": sid},
                    "metadata": {"session_id": sid},
                    "callbacks": [activity.LLMTrace(ACTOR, route, steps)],
                },
            )
            history = result["messages"]
            reply = _final_text(history) or FRIENDLY_FALLBACK
        except GraphRecursionError:
            log.warning("session=%s langgraph recursion limit exceeded", sid)
            reply = "I'm still working that out — could you give me a moment and ask again?"
        except RateLimitError:
            log.warning("session=%s openai rate limit", sid)
            reply = FRIENDLY_FALLBACK
        except APIStatusError as e:
            if _is_guardrail_block(e):
                log.info("session=%s stopped by a guardrail (HTTP %s)", sid, e.status_code)
                reply = GUARDRAIL_REPLY
                blocked = True
                # The blocked message is not kept: the next turn is answered as
                # if it had never been sent.
                history = before_turn
            else:
                log.warning("session=%s gateway answered %s: %s", sid, e.status_code, e)
                reply = FRIENDLY_FALLBACK
        except APIError as e:
            log.warning("session=%s openai api error: %s", sid, e)
            reply = FRIENDLY_FALLBACK
        except Exception as e:
            denied = _find_http_status_error(e)
            if denied is not None and denied.response.status_code in (401, 403):
                log.warning("session=%s tool call denied by gateway: %s", sid, denied)
                reply = ACCESS_DENIED_FALLBACK
            else:
                log.exception("session=%s unhandled error in /chat: %s", sid, e)
                reply = FRIENDLY_FALLBACK

        SESSIONS[sid] = _truncate(history)

    log.info(
        "session=%s reply_chars=%d elapsed_ms=%d",
        sid,
        len(reply),
        int((time.perf_counter() - started) * 1000),
    )
    return ChatResponse(response=reply, guardrails=guarded, blocked=blocked, steps=steps)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("agent:app", host="0.0.0.0", port=port, reload=False)
