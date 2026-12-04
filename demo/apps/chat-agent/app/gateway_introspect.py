"""Read the policies actually attached to each proxy, from the gateway itself.

The inspector's "policies attached" strip comes from here, never from a list
kept in this app: a hand-written list goes stale the moment someone changes a
proxy in the AI Workspace, and then the inspector is confidently wrong in
front of an audience.

The source is the gateway controller's management API (`/llm-proxies` and
`/mcp-proxies` on port 9090), which returns each deployed proxy with its
policy chain. Two things follow from that:

- It needs the gateway **admin** login. That is a much bigger credential than
  anything else this app holds, and it is used here only to read. Leave the
  three GATEWAY_CONTROLLER_* settings unset and the strip simply says the list
  is unavailable; nothing else in the app depends on it.
- Port 9090 is not open to the internet. On the gateway host the app reaches
  it directly; from a laptop it needs a tunnel:

      ssh -N -L 9090:localhost:9090 -i ~/.ssh/meridian-vm ubuntu@<vm-ip>

This shows what is *attached*, not what *fired*. A policy that rewrites a
request (PII masking, the prompt decorator) leaves no trace on a successful
response, so the app cannot observe it running.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlsplit

import httpx2

from . import config

log = logging.getLogger("meridian.introspect")

CACHE_TTL_SECONDS = 20
_cache: tuple[float, dict[str, Any]] | None = None


def _context_of(url: str | None, strip_mcp: bool = False) -> str | None:
    """The proxy context a configured URL points at."""
    if not url:
        return None
    path = urlsplit(url).path.rstrip("/")
    if strip_mcp and path.endswith("/mcp"):
        path = path[: -len("/mcp")]
    return path or None


def _summarise(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """context -> {name, display_name, policies[]} for a list of proxies."""
    out: dict[str, dict[str, Any]] = {}
    for item in items:
        spec = item.get("spec") or item.get("configuration", {}).get("spec") or {}
        context = spec.get("context")
        if not context:
            continue
        policies = []
        for p in (spec.get("globalPolicies") or spec.get("policies") or []):
            policies.append(
                {
                    "name": p.get("name", "?"),
                    "version": p.get("version") or "",
                    # Parameters say what the policy is configured to do, which
                    # is the question a presenter gets asked next.
                    "params": p.get("params") or {},
                }
            )
        # Policies attached to a single operation (for example model routing
        # on POST /chat/completions) are as much part of the proxy as the
        # proxy-wide ones, so they are listed after them.
        for p in (spec.get("operationPolicies") or []):
            paths = p.get("paths") or [{}]
            policies.append(
                {
                    "name": p.get("name", "?"),
                    "version": p.get("version") or "",
                    "params": (paths[0].get("params") or {}) if len(paths) == 1
                    else {"paths": [{"path": x.get("path"), "params": x.get("params") or {}} for x in paths]},
                }
            )
        out[context] = {
            "name": (item.get("metadata") or {}).get("name"),
            "display_name": spec.get("displayName"),
            "policies": policies,
        }
    return out


async def _fetch() -> dict[str, Any]:
    base = (config.GATEWAY_CONTROLLER_URL or "").rstrip("/")
    auth = (config.GATEWAY_CONTROLLER_USER or "", config.GATEWAY_CONTROLLER_PASSWORD or "")
    async with httpx2.AsyncClient(timeout=8, verify=config.TLS_VERIFY) as client:
        llm = await client.get(f"{base}/llm-proxies", auth=auth)
        llm.raise_for_status()
        mcp = await client.get(f"{base}/mcp-proxies", auth=auth)
        mcp.raise_for_status()
    llm_items = llm.json().get("proxies") or []
    mcp_items = mcp.json().get("mcpProxies") or mcp.json().get("proxies") or []
    return {"llm": _summarise(llm_items), "mcp": _summarise(mcp_items)}


async def policies() -> dict[str, Any]:
    """Policies for the proxies this app is configured to call."""
    global _cache

    if not (config.GATEWAY_CONTROLLER_URL and config.GATEWAY_CONTROLLER_PASSWORD):
        return {"ok": False, "error": "gateway controller access is not configured"}

    now = time.time()
    if _cache and now - _cache[0] < CACHE_TTL_SECONDS:
        data = _cache[1]
    else:
        try:
            data = await _fetch()
        except Exception as exc:
            # Expected from a laptop with no tunnel open. Say so; never guess.
            log.info("policy introspection unavailable (%s)", type(exc).__name__)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
        _cache = (now, data)

    def pick(kind: str, url: str | None, strip_mcp: bool = False) -> dict[str, Any] | None:
        context = _context_of(url, strip_mcp)
        if not context:
            return None
        found = data[kind].get(context)
        if not found:
            return {"context": context, "missing": True, "policies": []}
        return {"context": context, **found}

    return {
        "ok": True,
        "llm": {
            "guarded": pick("llm", config.LLM_BASE_URL_GUARDED),
            "unguarded": pick("llm", config.LLM_BASE_URL_UNGUARDED),
        },
        "mcp": {
            label: pick("mcp", url, strip_mcp=True)
            for label, url in config.mcp_servers().items()
        },
    }
