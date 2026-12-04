"""MCP client for the gateway-proxied Meridian servers.

Talks to more than one MCP proxy — Concierge and Reservations — and presents
their tools to the LLM as one flat tool list, remembering which server each
tool came from so a call goes back to the right one.

A session is opened per call and closed after it. The gateway is the
stateful party; it holds the `mcp-session-id`. Keeping no session state here
means the app can be restarted mid-demo without anything to clean up.

Tool schemas are cached with a TTL, so a turn that uses no tools costs one
round trip per server rather than two.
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
from .auth import tokens

log = logging.getLogger("meridian.mcp")

TOOL_CACHE_TTL_SECONDS = 300

_tools_cache: list[dict[str, Any]] | None = None
_tools_cache_at: float = 0.0
# tool name -> (server label, real tool name on that server)
_routes: dict[str, tuple[str, str]] = {}
# server label -> why its tools could not be listed. Surfaced in the turn
# trace: a demo where every MCP server is unreachable must say so on screen,
# not only in a log nobody is tailing.
_server_errors: dict[str, str] = {}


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
    url: str, force_refresh: bool = False, record: list[tuple[int, str]] | None = None
) -> AsyncIterator[ClientSession]:
    """Open an initialised MCP session against one gateway proxy."""
    # The bearer token is only sent when an OAuth client is configured.
    # Before `mcp-auth` is attached to a proxy the gateway accepts anonymous
    # calls, and this app has to work either way: the alternative is that
    # attaching the policy later becomes a change to the sample app, which
    # would make the demo's own story harder to tell.
    headers: dict[str, str] = {}
    if config.oauth_configured():
        token = await tokens.get(
            scope=config.OAUTH_SCOPE,
            resource=config.OAUTH_RESOURCE,
            force_refresh=force_refresh,
        )
        headers["Authorization"] = f"Bearer {token}"

    # Built directly rather than with the SDK's create_mcp_http_client, which
    # exposes no `verify` argument. TLS_VERIFY=false is needed only to test
    # against a self-signed gateway locally; the deployment uses Let's Encrypt.
    # The long read timeout matches the SDK's default: a server may hold a
    # response stream open.
    async with httpx2.AsyncClient(
        headers=headers,
        event_hooks={"response": [_recorder(record)]},
        verify=config.TLS_VERIFY,
        timeout=httpx2.Timeout(config.HTTP_TIMEOUT, read=300.0),
    ) as http_client:
        async with streamable_http_client(url, http_client=http_client) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                yield s


def _is_auth_error(exc: BaseException, _depth: int = 0) -> bool:
    """Is this the gateway rejecting our token?

    The MCP SDK runs its transport inside a task group, so a 401 does not
    arrive as an httpx.HTTPStatusError — it comes wrapped in an
    ExceptionGroup with the real error a level or two down. Matching only the
    top-level type silently disables the refresh-and-retry path, so walk the
    group and the cause chain.
    """
    if _depth > 5:
        return False
    if isinstance(exc, httpx2.HTTPStatusError):
        return exc.response.status_code in (401, 403)
    if isinstance(exc, BaseExceptionGroup):
        return any(_is_auth_error(sub, _depth + 1) for sub in exc.exceptions)
    for attr in ("__cause__", "__context__"):
        inner = getattr(exc, attr, None)
        if inner is not None and inner is not exc and _is_auth_error(inner, _depth + 1):
            return True
    return False


async def _with_retry(url: str, fn, record: list[tuple[int, str]] | None = None):
    """Run fn(session) against url, retrying once with a fresh token on 401/403.

    Covers a token revoked or a key manager rotated mid-demo, and costs
    nothing otherwise since the retry fails the same way.
    """
    for attempt in (0, 1):
        try:
            async with session(url, force_refresh=bool(attempt), record=record) as s:
                return await fn(s)
        except Exception as exc:
            if attempt == 0 and config.oauth_configured() and _is_auth_error(exc):
                log.warning("MCP call rejected, retrying with a fresh token")
                tokens.invalidate(config.OAUTH_SCOPE, config.OAUTH_RESOURCE)
                continue
            raise


def _as_function_tool(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    params = dict(schema or {"type": "object", "properties": {}})
    # `$schema` is meaningful to MCP but some providers reject unknown keys in
    # a function parameter schema.
    params.pop("$schema", None)
    params.setdefault("type", "object")
    params.setdefault("properties", {})
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description or name,
            "parameters": params,
        },
    }


async def list_tools(force: bool = False) -> list[dict[str, Any]]:
    """Every configured server's tools, as OpenAI function definitions."""
    global _tools_cache, _tools_cache_at, _routes

    if not force and _tools_cache is not None and time.time() - _tools_cache_at < TOOL_CACHE_TTL_SECONDS:
        return _tools_cache

    tools: list[dict[str, Any]] = []
    routes: dict[str, tuple[str, str]] = {}
    errors: dict[str, str] = {}

    for label, url in config.mcp_servers().items():
        try:
            result = await _with_retry(url, lambda s: s.list_tools())
        except Exception as exc:
            # One unreachable server must not take the whole agent down: the
            # other one's tools still work and the turn still answers.
            log.error("listing tools from %s failed: %s", label, exc)
            errors[label] = str(exc)[:300]
            continue

        for tool in result.tools:
            name = tool.name
            if name in routes:
                # Collision across servers. Namespace the newcomer rather than
                # silently routing its calls to the first server that claimed
                # the name.
                name = f"{label}__{tool.name}"
                log.warning("tool name %s claimed twice, exposing as %s", tool.name, name)
            routes[name] = (label, tool.name)
            tools.append(
                _as_function_tool(
                    name,
                    tool.description or "",
                    dict(getattr(tool, "input_schema", None) or {}),
                )
            )

    global _server_errors
    _tools_cache, _tools_cache_at, _routes = tools, time.time(), routes
    _server_errors = errors
    log.info(
        "%d tools across %d server(s), %d unreachable",
        len(tools), len(config.mcp_servers()), len(errors),
    )
    return tools


def server_errors() -> dict[str, str]:
    """Why each unreachable MCP server could not be listed, if any."""
    return dict(_server_errors)


async def call_tool(name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Call a tool, returning (text result, trace detail for the inspector)."""
    if not _routes:
        await list_tools()

    route = _routes.get(name)
    if not route:
        return (
            json.dumps({"error": f"No such tool '{name}'."}),
            {"server": None, "tool": name, "error": "unknown tool"},
        )

    label, real_name = route
    url = config.mcp_servers()[label]
    started = time.perf_counter()

    record: list[tuple[int, str]] = []
    try:
        result = await _with_retry(url, lambda s: s.call_tool(real_name, arguments), record)
    except Exception as exc:
        elapsed = (time.perf_counter() - started) * 1000
        refused = _refusal(record)
        if refused and refused[0] == 403:
            # The gateway's mcp-authz policy refused this tool for this caller:
            # the app's own identity may search but not, say, create a booking.
            log.info("tool %s refused by the gateway (403)", name)
            return (
                json.dumps({"error": "This action needs a signed-in guest. It is not available to the public assistant.",
                            "denied_by": "gateway", "status": 403}),
                {
                    "server": label,
                    "tool": real_name,
                    "arguments": arguments,
                    "ms": round(elapsed, 1),
                    "denied": True,
                    "status": 403,
                    "gateway_message": refused[1],
                },
            )
        log.error("tool %s failed: %s", name, exc)
        # The model gets a usable error rather than the turn dying, so it can
        # tell the guest something instead of the UI showing a stack trace.
        return (
            json.dumps({"error": f"The {label} service could not be reached."}),
            {
                "server": label,
                "tool": real_name,
                "arguments": arguments,
                "ms": round(elapsed, 1),
                "error": str(exc)[:500],
            },
        )

    elapsed = (time.perf_counter() - started) * 1000
    text = "\n".join(getattr(c, "text", "") for c in result.content if getattr(c, "text", ""))
    return (
        text or "{}",
        {
            "server": label,
            "tool": real_name,
            "arguments": arguments,
            "ms": round(elapsed, 1),
            "is_error": bool(getattr(result, "isError", False)),
            "chars": len(text),
            "result_preview": text[:800],
        },
    )


def routes() -> dict[str, tuple[str, str]]:
    return dict(_routes)
