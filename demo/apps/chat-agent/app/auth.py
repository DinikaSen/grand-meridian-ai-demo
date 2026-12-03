"""Client-credentials tokens from ThunderID, for the MCP hop.

The LLM proxy does not use these — it takes a static subscription key. Only
the MCP proxies are OAuth-protected.

Tokens are cached in memory until shortly before they expire, and minted
under a lock so a burst of concurrent turns produces one token request
rather than one per turn.
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx2

from . import config

log = logging.getLogger("meridian.auth")

# Mint a new token this long before the old one expires, so a token never
# expires in flight between our check and the gateway's.
EXPIRY_SKEW_SECONDS = 30


class TokenError(RuntimeError):
    """Raised when ThunderID will not issue a token. Carries the detail."""


class _Tokens:
    def __init__(self) -> None:
        self._cache: dict[tuple[str | None, str | None], tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    def invalidate(self, scope: str | None = None, resource: str | None = None) -> None:
        self._cache.pop((scope, resource), None)

    async def get(
        self,
        scope: str | None = None,
        resource: str | None = None,
        force_refresh: bool = False,
    ) -> str:
        key = (scope, resource)

        if not force_refresh:
            cached = self._cache.get(key)
            if cached and cached[1] > time.time():
                return cached[0]

        async with self._lock:
            # Re-check: another coroutine may have minted one while we waited.
            cached = self._cache.get(key)
            if not force_refresh and cached and cached[1] > time.time():
                return cached[0]

            if not (config.OAUTH_CLIENT_ID and config.OAUTH_CLIENT_SECRET):
                raise TokenError("OAUTH_CLIENT_ID and OAUTH_CLIENT_SECRET are not set")
            if not config.OAUTH_TOKEN_URL:
                raise TokenError("OAUTH_TOKEN_URL is not set")

            form = {"grant_type": "client_credentials"}
            if scope:
                form["scope"] = scope
            if resource:
                form["resource"] = resource

            async with httpx2.AsyncClient(
                verify=config.TLS_VERIFY, timeout=config.HTTP_TIMEOUT
            ) as client:
                try:
                    r = await client.post(
                        config.OAUTH_TOKEN_URL,
                        data=form,
                        auth=(config.OAUTH_CLIENT_ID, config.OAUTH_CLIENT_SECRET),
                        headers={"Accept": "application/json"},
                    )
                except httpx2.HTTPError as exc:
                    raise TokenError(f"cannot reach {config.OAUTH_TOKEN_URL}: {exc}") from exc

            if r.status_code != 200:
                raise TokenError(
                    f"token request rejected ({r.status_code}): {r.text[:300]}"
                )

            payload = r.json()
            token = payload.get("access_token")
            if not token:
                raise TokenError(f"no access_token in response: {str(payload)[:200]}")

            ttl = int(payload.get("expires_in", 3600))
            expiry = time.time() + max(ttl - EXPIRY_SKEW_SECONDS, 10)
            self._cache[key] = (token, expiry)
            log.info("minted MCP token, valid %ss", ttl)
            return token


tokens = _Tokens()
