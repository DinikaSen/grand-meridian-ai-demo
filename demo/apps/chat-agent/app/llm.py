"""Chat completions through the gateway's LLM proxy.

Spoken to directly over HTTP rather than through the OpenAI SDK, because the
inspector needs the exact bytes on both sides. When a guardrail blocks a
request the gateway answers with a non-2xx and a body explaining which policy
fired — the single most useful thing this demo can put on screen — and an SDK
raises that away into an exception type with the detail trimmed off.

The proxy is OpenAI-compatible but carries **no `/v1` segment**: the
endpoints are `<base>/chat/completions` and `<base>/models`.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx2

from . import config

log = logging.getLogger("meridian.llm")

# Response headers worth showing. The whole set is noise, and some of it
# (anything resembling a credential) should not be on a projector.
INTERESTING_HEADERS = (
    "x-request-id",
    "x-correlation-id",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
    "retry-after",
    "x-guardrail",
    "x-policy",
    "content-type",
)


def _infra_hint(status: int) -> str:
    """Say what a non-policy failure probably means, in words that point at a fix."""
    return {
        401: "the gateway rejected the subscription key — check LLM_API_KEY",
        403: "the subscription key is not allowed on this proxy",
        404: "no such proxy at this URL — check LLM_BASE_URL_* and that the proxy is deployed",
        502: "the gateway could not reach the model provider",
        503: "the gateway or the provider is unavailable",
        504: "the model provider timed out",
    }.get(status, f"gateway returned {status}")


class LLMError(RuntimeError):
    """A call the gateway refused. `detail` carries what it said."""

    def __init__(self, message: str, detail: dict[str, Any]):
        super().__init__(message)
        self.detail = detail


def _headers_of_interest(headers) -> dict[str, str]:
    out = {}
    for k, v in headers.items():
        lk = k.lower()
        if lk in INTERESTING_HEADERS or lk.startswith(("x-guardrail", "x-policy", "x-wso2")):
            out[k] = v
    return out


async def chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    guarded: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """One completion. Returns (message, trace).

    `trace` is what the inspector renders: which proxy was used, the request
    body as sent, the status, selected headers, and the response body or the
    gateway's refusal.
    """
    base = config.llm_base(guarded)
    if not base:
        raise LLMError("no LLM proxy configured", {"stage": "config"})

    url = base.rstrip("/") + "/chat/completions"
    body: dict[str, Any] = {"model": config.LLM_MODEL, "messages": messages}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    trace: dict[str, Any] = {
        "guardrails": guarded,
        "url": url,
        "model": config.LLM_MODEL,
        "request": body,
        "tool_count": len(tools or []),
    }

    started = time.perf_counter()
    try:
        async with httpx2.AsyncClient(
            verify=config.TLS_VERIFY, timeout=config.HTTP_TIMEOUT
        ) as client:
            r = await client.post(
                url,
                json=body,
                headers={
                    config.LLM_API_KEY_HEADER: config.llm_key(guarded) or "",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
    except httpx2.HTTPError as exc:
        trace["ms"] = round((time.perf_counter() - started) * 1000, 1)
        trace["error"] = f"cannot reach the LLM proxy: {exc}"
        raise LLMError(str(exc), trace) from exc

    trace["ms"] = round((time.perf_counter() - started) * 1000, 1)
    trace["status"] = r.status_code
    trace["response_headers"] = _headers_of_interest(r.headers)

    try:
        payload = r.json()
    except (json.JSONDecodeError, ValueError):
        payload = {"raw": r.text[:2000]}
    trace["response"] = payload

    if r.status_code >= 400:
        # Which kind of failure this is matters more than it looks. A 404 from
        # a proxy that was never created, or a 401 from a wrong subscription
        # key, would otherwise be reported as "blocked" — and a broken demo
        # that looks like a working guardrail is the worst possible outcome:
        # someone narrates a policy firing while nothing is firing at all.
        if r.status_code in (401, 403, 404, 502, 503, 504):
            trace["kind"] = "infrastructure"
            trace["error"] = _infra_hint(r.status_code)
        elif r.status_code == 429:
            trace["kind"] = "rate_limited"
            trace["blocked"] = True
        else:
            trace["kind"] = "policy"
            trace["blocked"] = True
        raise LLMError(f"gateway returned {r.status_code}", trace)

    choices = payload.get("choices") or []
    if not choices:
        trace["error"] = "no choices in response"
        raise LLMError("the model returned nothing", trace)

    message = choices[0].get("message") or {}
    usage = payload.get("usage") or {}
    if usage:
        trace["usage"] = usage
    trace["finish_reason"] = choices[0].get("finish_reason")
    return message, trace


async def models(guarded: bool = True) -> dict[str, Any]:
    """List the models the proxy exposes. Used by /diag, not by a turn."""
    base = config.llm_base(guarded)
    if not base:
        return {"error": "no LLM proxy configured"}
    async with httpx2.AsyncClient(
        verify=config.TLS_VERIFY, timeout=config.HTTP_TIMEOUT
    ) as client:
        r = await client.get(
            base.rstrip("/") + "/models",
            headers={config.LLM_API_KEY_HEADER: config.llm_key(guarded) or ""},
        )
    try:
        return {"status": r.status_code, "body": r.json()}
    except (json.JSONDecodeError, ValueError):
        return {"status": r.status_code, "body": r.text[:500]}
