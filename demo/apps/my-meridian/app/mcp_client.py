"""MCP client for the Stay proxy, acting as the signed-in guest.

The difference from the anonymous app is one header, and that header is the
entire point: the guest's own access token goes with every call, so the
gateway can decide what this *person* may see rather than what this
*application* may see.

Nothing is cached across sessions. Two guests signed in at once must never
share a tool list — Alice sees four tools and the front desk sees seven, and
a cache keyed on anything but the user would hand one of them the other's.
That is precisely the bug this demo exists to argue against, so the cache is
per session and short-lived.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from typing import Any, AsyncIterator

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from . import config

log = logging.getLogger("mymeridian.mcp")

TOOL_CACHE_TTL_SECONDS = 120


def _recorder(record: list[tuple[int, str]] | None):
    """An httpx2 response hook that notes any refusal the gateway sends.

    The MCP SDK turns every non-2xx into the same "Server returned an error
    response", which hides the one fact that matters here: a 403 from the
    gateway's mcp-authz policy is the policy doing its job, not an outage.
    """

    async def on_response(response) -> None:
        if record is not None and response.status_code >= 400:
            await response.aread()
            record.append((response.status_code, response.text[:300]))

    return on_response


def _refusal(record: list[tuple[int, str]]) -> tuple[int, str] | None:
    """The gateway's 401/403 for this call, if that is what happened."""
    for status, body in reversed(record):
        if status in (401, 403):
            return status, body
    return None


@contextlib.asynccontextmanager
async def session(
    access_token: str, record: list[tuple[int, str]] | None = None
) -> AsyncIterator[ClientSession]:
    """An MCP session carrying one guest's token."""
    if not config.MCP_STAY_URL:
        raise RuntimeError("MCP_STAY_URL is not set")

    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {access_token}"},
        event_hooks={"response": [_recorder(record)]},
        verify=config.TLS_VERIFY,
        timeout=httpx2.Timeout(config.HTTP_TIMEOUT, read=300.0),
    ) as http_client:
        async with streamable_http_client(config.MCP_STAY_URL, http_client=http_client) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                yield s


def _as_function_tool(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    params = dict(schema or {"type": "object", "properties": {}})
    params.pop("$schema", None)
    params.setdefault("type", "object")
    params.setdefault("properties", {})
    return {
        "type": "function",
        "function": {"name": name, "description": description or name, "parameters": params},
    }


async def list_tools(sess: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """This guest's tools. Returns (tools, error).

    Cached on the session, never globally — see the module docstring.
    """
    cached = sess.get("_tools")
    if cached and time.time() - cached[1] < TOOL_CACHE_TTL_SECONDS:
        return cached[0], None

    try:
        async with session(sess["access_token"]) as s:
            result = await s.list_tools()
    except Exception as exc:
        log.error("listing tools for %s failed: %s", sess["subject"], exc)
        return [], str(exc)[:300]

    tools = [
        _as_function_tool(
            t.name, t.description or "", dict(getattr(t, "input_schema", None) or {})
        )
        for t in result.tools
    ]
    sess["_tools"] = (tools, time.time())
    log.info("%s sees %d tools", sess["subject"], len(tools))
    return tools, None


async def call_tool(
    sess: dict[str, Any], name: str, arguments: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Call a tool as this guest. Returns (text, trace detail)."""
    started = time.perf_counter()
    record: list[tuple[int, str]] = []
    try:
        async with session(sess["access_token"], record) as s:
            result = await s.call_tool(name, arguments)
    except Exception as exc:
        elapsed = (time.perf_counter() - started) * 1000
        refused = _refusal(record)
        if refused:
            status, body = refused
            log.info("tool %s refused for %s by the gateway (%s)", name, sess["subject"], status)
            message = (
                "This action is not available on your account."
                if status == 403
                else "Your sign-in is no longer valid. Please sign in again."
            )
            return (
                json.dumps({"error": message, "denied_by": "gateway", "status": status}),
                {
                    "server": "stay",
                    "tool": name,
                    "arguments": arguments,
                    "as_user": sess["subject"],
                    "ms": round(elapsed, 1),
                    "denied": True,
                    "status": status,
                    "gateway_message": body,
                },
            )
        log.error("tool %s failed for %s: %s", name, sess["subject"], exc)
        return (
            json.dumps({"error": "That service could not be reached."}),
            {
                "server": "stay",
                "tool": name,
                "arguments": arguments,
                "as_user": sess["subject"],
                "ms": round(elapsed, 1),
                "error": str(exc)[:400],
            },
        )

    elapsed = (time.perf_counter() - started) * 1000
    text = "\n".join(getattr(c, "text", "") for c in result.content if getattr(c, "text", ""))
    return (
        text or "{}",
        {
            "server": "stay",
            "tool": name,
            "arguments": arguments,
            "as_user": sess["subject"],
            "ms": round(elapsed, 1),
            "is_error": bool(getattr(result, "isError", False)),
            "chars": len(text),
            "result_preview": text[:800],
        },
    )
