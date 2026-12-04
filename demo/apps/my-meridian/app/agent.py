"""The turn loop, acting as the signed-in guest.

Same shape as the anonymous app's loop, with two differences worth naming.

Every tool call carries the guest's token, so the trace records *who* each
call was made as. And the trace records how many tools this guest was
offered, which is the number that changes between a Silver member, a
Platinum member and a front-desk user — the single clearest way to show
`mcp-authz` doing its job.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any

from . import config, llm, mcp_client

log = logging.getLogger("mymeridian.agent")

BLOCKED_REPLY = (
    "I can't help with that one. Is there something about your stay I can "
    "help with instead?"
)


async def run_turn(sess: dict[str, Any], user_message: str) -> tuple[str, dict[str, Any]]:
    """Run one turn for this session. Returns (reply, trace)."""
    trace: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "at": time.time(),
        "user_message": user_message,
        "as_user": sess["subject"],
        "roles": sess.get("roles") or [],
        "guardrails": True,
        "llm_base": config.LLM_BASE_URL,
        "steps": [],
        "tool_calls": [],
        "blocked": False,
        "outcome": None,
    }
    started = time.perf_counter()

    history = sess.setdefault("history", [])
    messages = list(history)
    if not any(m.get("role") == "system" for m in messages):
        roles = " ".join(sess.get("roles") or []).lower()
        staff = "front" in roles or "staff" in roles
        messages.insert(0, {"role": "system",
                            "content": config.STAFF_SYSTEM_PROMPT if staff else config.SYSTEM_PROMPT})
    messages.append({"role": "user", "content": user_message})

    tools, tool_error = await mcp_client.list_tools(sess)
    trace["tools_available"] = [t["function"]["name"] for t in tools]
    # The headline number for the authorization story: same app, same MCP,
    # different people, different tool counts.
    trace["tool_count"] = len(tools)
    if tool_error:
        trace["mcp_errors"] = {"stay": tool_error}

    reply = ""
    for iteration in range(config.MAX_TOOL_ITERATIONS):
        try:
            message, step = await llm.chat(
                messages, tools or None, True, user_token=sess.get("access_token")
            )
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
                reply = "You've reached your usage limit for now. Please try again shortly."
            else:
                reply = "I can't reach the assistant service at the moment."
            trace["reply"] = reply
            return reply, trace

        step["iteration"] = iteration
        trace["steps"].append(step)
        messages.append(message)

        calls = message.get("tool_calls") or []
        if not calls:
            reply = (message.get("content") or "").strip()
            break

        for call in calls:
            fn = call.get("function") or {}
            name = fn.get("name") or ""
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except json.JSONDecodeError:
                args = {}
                log.warning("tool %s got unparseable arguments", name)

            text, detail = await mcp_client.call_tool(sess, name, args)
            detail["iteration"] = iteration
            trace["tool_calls"].append(detail)
            messages.append(
                {"role": "tool", "tool_call_id": call.get("id"), "content": text}
            )
    else:
        reply = "I'm having trouble finishing that one. Could you narrow it down?"
        trace["outcome"] = "iteration_limit"

    if not reply:
        reply = "I don't have an answer for that."

    trace["ms"] = round((time.perf_counter() - started) * 1000, 1)
    trace["reply"] = reply
    if trace["outcome"] is None:
        trace["outcome"] = "answered"

    sess["history"] = _truncate(messages)
    return reply, trace


def _truncate(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bound prompt growth, never starting the window on an orphaned message."""
    if len(history) <= config.MAX_SESSION_MESSAGES:
        return history
    system = [m for m in history[:1] if m.get("role") == "system"]
    rest = history[len(system):]
    cut = max(len(rest) - (config.MAX_SESSION_MESSAGES - len(system)), 0)
    while cut < len(rest) and rest[cut].get("role") in ("tool", "assistant"):
        if rest[cut].get("role") == "assistant" and not rest[cut].get("tool_calls"):
            break
        cut += 1
    return system + rest[cut:]
