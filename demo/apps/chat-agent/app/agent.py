"""The turn loop: prompt, tools, repeat until the model stops asking.

Everything that happens in a turn is recorded into one trace object. That
trace is the inspector, and it is the reason this app exists at all — a chat
window that answers questions proves nothing about a gateway. Showing that
the same question took a different path because a policy was attached does.

A blocked request is a normal outcome here, not an exception to be logged
and swallowed. When the gateway refuses, the guest sees a plain sentence and
the inspector shows which policy fired and what it said.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any

from . import config, llm, mcp_client
from .auth import TokenError

log = logging.getLogger("meridian.agent")

# What the guest sees when the gateway refuses the request. Deliberately
# calm and non-technical: the interesting detail belongs in the inspector,
# not in the chat bubble.
BLOCKED_REPLY = (
    "I can't help with that one. Is there something about your stay at "
    "Meridian I can help with instead?"
)


def _tool_calls_of(message: dict[str, Any]) -> list[dict[str, Any]]:
    return message.get("tool_calls") or []


async def run_turn(
    user_message: str,
    history: list[dict[str, Any]],
    guarded: bool,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Run one turn.

    Returns (reply, updated history, trace).
    """
    trace: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "at": time.time(),
        "user_message": user_message,
        "guardrails": guarded,
        "llm_base": config.llm_base(guarded),
        "steps": [],
        "tool_calls": [],
        "blocked": False,
        "outcome": None,
    }
    started = time.perf_counter()

    messages = list(history)
    if config.SEND_APP_SYSTEM_PROMPT and not any(m.get("role") == "system" for m in messages):
        # The app sends its own system prompt. When the gateway's
        # prompt-decorator policy is attached it injects one too, and showing
        # that the gateway's survives alongside the app's is a beat in itself:
        # platform owners can set rules the application cannot remove.
        messages.insert(0, {"role": "system", "content": config.FALLBACK_SYSTEM_PROMPT})
    messages.append({"role": "user", "content": user_message})

    try:
        tools = await mcp_client.list_tools()
        trace["tools_available"] = [t["function"]["name"] for t in tools]
        errs = mcp_client.server_errors()
        if errs:
            trace["mcp_errors"] = errs
    except TokenError as exc:
        tools = []
        trace["tools_available"] = []
        trace["tool_error"] = f"no MCP token: {exc}"
        log.error("MCP tools unavailable: %s", exc)
    except Exception as exc:
        tools = []
        trace["tools_available"] = []
        trace["tool_error"] = str(exc)[:400]
        log.error("MCP tools unavailable: %s", exc)

    reply = ""
    for iteration in range(config.MAX_TOOL_ITERATIONS):
        try:
            message, step = await llm.chat(messages, tools or None, guarded)
        except llm.LLMError as exc:
            step = exc.detail
            step["iteration"] = iteration
            trace["steps"].append(step)
            kind = step.get("kind")
            trace["blocked"] = bool(step.get("blocked"))
            trace["outcome"] = {
                "policy": "blocked",
                "rate_limited": "rate_limited",
                "infrastructure": "error",
            }.get(kind, "error")
            trace["ms"] = round((time.perf_counter() - started) * 1000, 1)

            if kind == "policy":
                reply = BLOCKED_REPLY
            elif kind == "rate_limited":
                reply = "We're getting a lot of requests right now. Please try again in a moment."
            else:
                # Deliberately not the guardrail wording: this is the app or
                # the gateway being misconfigured, and saying otherwise would
                # send whoever is demoing looking in the wrong place.
                reply = "I can't reach the assistant service at the moment."

            # Recorded so the presenter view can rebuild the thread when it
            # resumes a session started in the landing page's widget.
            trace["reply"] = reply

            # History is left untouched. A refused turn should not poison the
            # next one with a dangling user message the model never answered.
            return reply, history, trace

        step["iteration"] = iteration
        trace["steps"].append(step)
        messages.append(message)

        calls = _tool_calls_of(message)
        if not calls:
            reply = (message.get("content") or "").strip()
            break

        for call in calls:
            fn = call.get("function") or {}
            name = fn.get("name") or ""
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {}
                log.warning("tool %s got unparseable arguments: %s", name, str(raw_args)[:200])

            result_text, detail = await mcp_client.call_tool(name, args)
            detail["iteration"] = iteration
            trace["tool_calls"].append(detail)

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": result_text,
                }
            )
    else:
        # Ran out of iterations with the model still asking for tools.
        reply = (
            "I'm having trouble finishing that one. Could you narrow it down a little?"
        )
        trace["outcome"] = "iteration_limit"

    if not reply:
        reply = "I don't have an answer for that."

    trace["ms"] = round((time.perf_counter() - started) * 1000, 1)
    trace["reply"] = reply
    if trace["outcome"] is None:
        trace["outcome"] = "answered"

    # Only a turn that completed goes into history.
    history = _truncate(messages)
    return reply, history, trace


def _truncate(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bound prompt growth.

    Never start the window on a `tool` message: without the assistant message
    carrying its `tool_calls` it is an orphan and the API rejects the whole
    request. Keep any leading system message.
    """
    if len(history) <= config.MAX_SESSION_MESSAGES:
        return history

    system = [m for m in history[:1] if m.get("role") == "system"]
    rest = history[len(system):]
    cut = len(rest) - (config.MAX_SESSION_MESSAGES - len(system))
    cut = max(cut, 0)
    while cut < len(rest) and rest[cut].get("role") in ("tool", "assistant"):
        # Also skip an assistant message that opens the window, in case it
        # carries tool_calls whose results were just trimmed away.
        if rest[cut].get("role") == "assistant" and not rest[cut].get("tool_calls"):
            break
        cut += 1
    return system + rest[cut:]
