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
    detail       call-specific facts: arguments, scopes on the token, usage
    children     for an A2A call, the events the other agent reported

Tokens are never included. For the identity behind a call, only a few claims
of the access token are kept: who it is for, what it may be used at and which
scopes it carries.

This file is the same in every agent's directory; each is built separately.
"""

from __future__ import annotations

import base64
import contextvars
import json
import time
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler

PREVIEW_CHARS = 400

_events: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar("activity", default=None)


def start() -> list[dict[str, Any]]:
    """Begin recording for the request being handled. Returns the list that
    fills up, so the caller can return it with the reply."""
    events: list[dict[str, Any]] = []
    _events.set(events)
    return events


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
    }


class LLMTrace(AsyncCallbackHandler):
    """Records each model call an agent makes: which route it went through,
    what the model asked for, the tokens it cost, and a refusal by a guardrail
    as a refusal rather than as a failure."""

    def __init__(self, actor: str, route: str, events: list[dict[str, Any]]):
        self.actor = actor
        self.route = route
        self.events = events
        self._started: dict[UUID, float] = {}

    async def on_chat_model_start(self, serialized: dict[str, Any], messages: list[list[Any]], *, run_id: UUID, **kwargs: Any) -> None:
        self._started[run_id] = time.perf_counter()

    def _base(self, run_id: UUID) -> dict[str, Any]:
        started = self._started.pop(run_id, None)
        return {
            "actor": self.actor,
            "kind": "llm",
            "target": f"LLM provider, {self.route} route",
            "ms": round((time.perf_counter() - started) * 1000) if started else None,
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
