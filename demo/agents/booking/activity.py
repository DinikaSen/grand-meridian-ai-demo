"""What an agent did to answer one request, as an ordered list of calls.

The demo's chat page shows this next to each reply, the way a browser's
network panel shows requests: who called what, with which identity, how long
it took and how it ended. Everything here is something the agent observed
itself. Nothing is reconstructed afterwards.

Each event is a plain dict:

    actor        which agent made the call
    kind         "llm", "mcp" or "a2a"
    target       what was called, in words
    title        the operation: a tool name, a model, an A2A method
    status       "ok", "denied" (the gateway refused: 401/403), "blocked"
                 (a guardrail stopped it) or "error"
    http_status  when one was seen
    ms           how long the call took
    at           when the call started, epoch milliseconds
    detail       call-specific facts: arguments, scopes on the token, usage
    wire         the HTTP exchange itself, as this agent sent and received it:
                 method, url, status, request and response headers and bodies
    children     for an A2A call, the events the other agent reported

The wire record is taken at the HTTP client, from the request that went out
and the response that came back. Nothing in it is written for display, with
three exceptions that are marked where they apply: credentials in headers are
masked, an LLM request is shortened (see trim_llm_request), and long strings
are cut. For the identity behind a call the token's claims are kept, decoded;
the token itself never is.

This file is the same in every agent's directory; each is built separately.
"""

from __future__ import annotations

import base64
import contextvars
import json
import time
from typing import Any, Callable
from uuid import UUID

import httpx
from langchain_core.callbacks import AsyncCallbackHandler

PREVIEW_CHARS = 400
# Longest string kept inside a recorded body; the rest is counted, not shown.
BODY_STRING_CHARS = 1500
# Headers whose value is a credential. The name is kept, the value is not.
HANDSHAKE = {"initialize", "notifications/initialized", "tools/list"}
SECRET_HEADERS = {"authorization", "proxy-authorization", "api-key", "x-api-key", "cookie", "set-cookie"}

_events: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar("activity", default=None)
# HTTP exchanges seen during this request and not yet attached to an event.
_wire: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar("activity_wire", default=None)


def start() -> list[dict[str, Any]]:
    """Begin recording for the request being handled. Returns the list that
    fills up, so the caller can return it with the reply."""
    events: list[dict[str, Any]] = []
    _events.set(events)
    _wire.set([])
    return events


def now_ms() -> int:
    return int(time.time() * 1000)


def current() -> list[dict[str, Any]]:
    return _events.get() or []


def record(event: dict[str, Any], into: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    target = into if into is not None else _events.get()
    if target is not None:
        target.append(event)
    return event


def preview(value: Any, limit: int = PREVIEW_CHARS) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


def claims_summary(token: str | None) -> dict[str, Any]:
    """The few claims worth showing from an access token. The signature is not
    checked here; the gateway does that. Returns {} if the token is not a JWT."""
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


# ---- the HTTP exchange behind a call ----------------------------------------


def _headers(headers: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in headers.items():
        if not value:
            continue
        if name.lower() in SECRET_HEADERS:
            scheme = value.split(" ", 1)[0] if " " in value else ""
            out[name] = f"{scheme} ••••••••  (masked)".strip()
        else:
            out[name] = value
    return out


def _shorten(value: Any) -> Any:
    """Cut long strings inside a body, keeping its shape."""
    if isinstance(value, str):
        extra = len(value) - BODY_STRING_CHARS
        return value if extra <= 0 else f"{value[:BODY_STRING_CHARS]}… (+{extra} characters)"
    if isinstance(value, list):
        return [_shorten(v) for v in value]
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    return value


def _body(raw: bytes | None, content_type: str) -> Any:
    """A body as JSON where it is JSON, else as text. A server-sent-event
    stream is shown as the JSON its data lines carry."""
    if not raw:
        return None
    text = raw.decode("utf-8", "replace")
    if "text/event-stream" in content_type:
        found = []
        for line in text.splitlines():
            if line.startswith("data:"):
                try:
                    found.append(json.loads(line[5:].strip()))
                except ValueError:
                    pass
        if found:
            return _shorten(found[0] if len(found) == 1 else found)
    try:
        return _shorten(json.loads(text))
    except ValueError:
        return _shorten(text)


def exchange(response: httpx.Response) -> dict[str, Any]:
    """One request and its response, as sent and received. The response body
    must already have been read."""
    request = response.request
    try:
        sent = request.content
    except httpx.RequestNotRead:
        sent = None
    try:
        received = response.content
    except httpx.ResponseNotRead:
        received = None
    return {
        "method": request.method,
        "url": str(request.url),
        "status": response.status_code,
        "reason": response.reason_phrase,
        "http_version": response.http_version,
        "request_headers": _headers(request.headers),
        "request_body": _body(sent, request.headers.get("content-type", "")),
        "response_headers": _headers(response.headers),
        "response_body": _body(received, response.headers.get("content-type", "")),
        "notes": [],
    }


async def _capture(response: httpx.Response) -> None:
    """httpx response hook: keep the exchange for the event that caused it.
    Only POSTs are read. A GET here is an MCP listening stream, which stays
    open and has no body to wait for."""
    wire = _wire.get()
    if wire is None or response.request.method != "POST":
        return
    try:
        await response.aread()  # cached: the caller still reads the same bytes
    except Exception:
        return
    wire.append(exchange(response))


def capturing_client(**kwargs: Any) -> httpx.AsyncClient:
    """An httpx client that records each POST it makes while a request is
    being recorded, and behaves as an ordinary client otherwise."""
    return httpx.AsyncClient(event_hooks={"response": [_capture]}, **kwargs)


def mcp_client_factory(
    headers: dict[str, str] | None = None, timeout: httpx.Timeout | None = None, auth: httpx.Auth | None = None
) -> httpx.AsyncClient:
    """What the MCP client uses to make its HTTP client, with recording added.
    Timeouts are the MCP SDK's own defaults."""
    kwargs: dict[str, Any] = {"timeout": timeout or httpx.Timeout(30, read=300)}
    if headers is not None:
        kwargs["headers"] = headers
    if auth is not None:
        kwargs["auth"] = auth
    return capturing_client(**kwargs)


def take(match: Callable[[dict[str, Any]], bool]) -> dict[str, Any] | None:
    """Remove and return the latest recorded exchange that `match` accepts."""
    wire = _wire.get() or []
    for i in range(len(wire) - 1, -1, -1):
        if match(wire[i]):
            return wire.pop(i)
    return None


def take_tool_call(name: str) -> dict[str, Any] | None:
    """The MCP `tools/call` request for this tool. If the gateway refused
    before that request was made, the refused request instead."""

    def is_call(x: dict[str, Any]) -> bool:
        body = x.get("request_body")
        return isinstance(body, dict) and body.get("method") == "tools/call" and (body.get("params") or {}).get("name") == name

    found = take(is_call) or take(lambda x: "/chat/completions" not in x["url"] and x["status"] >= 400)
    # Each tool call opens its own MCP session. Its handshake requests are not
    # shown; drop them so they do not pile up over a turn.
    wire = _wire.get()
    if wire:
        wire[:] = [
            x for x in wire
            if not (isinstance(x.get("request_body"), dict) and x["request_body"].get("method") in HANDSHAKE and x["status"] < 400)
        ]
    return found


def trim_llm_request(wire: dict[str, Any] | None) -> dict[str, Any] | None:
    """Shorten an LLM request for display. The whole conversation and every
    tool definition is sent on each call; shown in full they bury the part
    that changed. Kept: the system prompt, the last two messages, the tool
    names. The record says so."""
    if not wire or not isinstance(wire.get("request_body"), dict):
        return wire
    body = dict(wire["request_body"])
    messages = body.get("messages")
    changed = False
    if isinstance(messages, list) and len(messages) > 3:
        body["messages"] = [messages[0], f"… {len(messages) - 3} earlier messages not shown …", *messages[-2:]]
        changed = True
    tools = body.get("tools")
    if isinstance(tools, list) and tools:
        body["tools"] = [((t.get("function") or {}).get("name") or t.get("name")) if isinstance(t, dict) else t for t in tools]
        changed = True
    if changed:
        wire["request_body"] = body
        wire["notes"].append(
            "Request body shortened for display: tool definitions are listed by name and earlier messages are left out. Everything else is as sent."
        )
    return wire


class LLMTrace(AsyncCallbackHandler):
    """Records each model call an agent makes: which route it went through,
    what the model asked for, the tokens it cost, and a refusal by a guardrail
    as a refusal rather than as a failure."""

    def __init__(self, actor: str, route: str, events: list[dict[str, Any]]):
        self.actor = actor
        self.route = route
        self.events = events
        self._started: dict[UUID, tuple[float, int]] = {}

    async def on_chat_model_start(self, serialized: dict[str, Any], messages: list[list[Any]], *, run_id: UUID, **kwargs: Any) -> None:
        self._started[run_id] = (time.perf_counter(), now_ms())

    def _base(self, run_id: UUID) -> dict[str, Any]:
        started, at = self._started.pop(run_id, (None, None))
        return {
            "actor": self.actor,
            "kind": "llm",
            "target": f"LLM provider, {self.route} route",
            "at": at,
            "ms": round((time.perf_counter() - started) * 1000) if started else None,
            "wire": trim_llm_request(take(lambda x: "/chat/completions" in x["url"])),
        }

    async def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        event = self._base(run_id)
        usage = (getattr(response, "llm_output", None) or {}).get("token_usage") or {}
        model = (getattr(response, "llm_output", None) or {}).get("model_name")
        asked: list[str] = []
        try:
            message = response.generations[0][0].message
            asked = [c.get("name") for c in (getattr(message, "tool_calls", None) or []) if c.get("name")]
        except Exception:
            pass
        event.update(
            title=model or "chat completion",
            status="ok",
            http_status=200,
            detail={
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "model_asked_for": asked or "a reply to the guest",
            },
        )
        record(event, self.events)

    async def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        event = self._base(run_id)
        code = getattr(error, "status_code", None)
        body = getattr(error, "body", None)
        message = body.get("message") if isinstance(body, dict) else None
        # A guardrail answers 4xx with {type, message: {interveningGuardrail,
        # actionReason, ...}} instead of forwarding the request to the model.
        guardrail = message.get("interveningGuardrail") if isinstance(message, dict) else None
        blocked = bool(guardrail) or (isinstance(code, int) and 400 <= code < 500 and code not in (401, 403, 404, 408, 429))
        event.update(
            title="chat completion",
            status="blocked" if blocked else "error",
            http_status=code,
            detail={
                "guardrail": guardrail,
                "reason": message.get("actionReason") if isinstance(message, dict) else preview(str(error), 200),
                "assessment": preview(message.get("assessments"), 200) if isinstance(message, dict) and message.get("assessments") else None,
                "reached_the_model": not blocked,
            },
        )
        record(event, self.events)
