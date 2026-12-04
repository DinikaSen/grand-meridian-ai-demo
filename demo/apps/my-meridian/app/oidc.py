"""OIDC authorization-code login against ThunderID, with PKCE.

Sessions live in memory. Restarting the app signs everyone out, which for a
demo is a feature: each run starts clean and nobody inherits the last
presenter's login.

## Why PKCE on a confidential client

The client secret alone would do here. PKCE is on anyway because the
authorization code is the thing that ends up in a URL, a browser history and
sometimes a projector, and a demo that models the careless version teaches
the careless version.

## The ID token is read, not trusted

`id_token` is decoded without verifying its signature, only to put a name on
screen. It came straight from ThunderID's token endpoint over TLS in direct
response to our own request, so there is no second party to lie about it.

What matters is that the **access token** is never inspected here and never
used for an authorization decision in this app. It is forwarded to the
gateway, which validates it properly. Deciding anything locally from an
unverified token is how an app ends up trusting a claim it should have
checked.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx2

from . import config

log = logging.getLogger("mymeridian.oidc")

# state -> (code_verifier, created_at). Short-lived, cleaned opportunistically.
_pending: dict[str, tuple[str, float]] = {}
PENDING_TTL = 600

# session id -> session dict
_sessions: dict[str, dict[str, Any]] = {}


class LoginError(RuntimeError):
    pass


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_jwt_payload(token: str) -> dict[str, Any]:
    """A JWT's claims without verifying it. See the module docstring."""
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}


def _sweep() -> None:
    now = time.time()
    for state, (_, created) in list(_pending.items()):
        if now - created > PENDING_TTL:
            _pending.pop(state, None)


def begin() -> str:
    """Start a login. Returns the URL to send the browser to."""
    if not (config.OIDC_ISSUER and config.OIDC_CLIENT_ID):
        raise LoginError("OIDC_ISSUER and OIDC_CLIENT_ID must be set")

    _sweep()
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    _pending[state] = (verifier, time.time())

    params = {
        "response_type": "code",
        "client_id": config.OIDC_CLIENT_ID,
        "redirect_uri": config.OIDC_REDIRECT_URI,
        "scope": config.OIDC_SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{config.OIDC_ISSUER}/oauth2/authorize?{urlencode(params)}"


async def complete(code: str, state: str) -> str:
    """Exchange the code for tokens and create a session. Returns its id."""
    verifier_entry = _pending.pop(state, None)
    if not verifier_entry:
        # Also covers a replayed or expired state, which is the point of
        # consuming it rather than just comparing it.
        raise LoginError("unknown or expired login state — start again")
    verifier = verifier_entry[0]

    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": config.OIDC_REDIRECT_URI,
        "client_id": config.OIDC_CLIENT_ID,
        "code_verifier": verifier,
    }

    async with httpx2.AsyncClient(
        verify=config.TLS_VERIFY, timeout=config.HTTP_TIMEOUT
    ) as client:
        try:
            r = await client.post(
                f"{config.OIDC_ISSUER}/oauth2/token",
                data=form,
                auth=(config.OIDC_CLIENT_ID or "", config.OIDC_CLIENT_SECRET or ""),
                headers={"Accept": "application/json"},
            )
        except httpx2.HTTPError as exc:
            raise LoginError(f"cannot reach ThunderID: {exc}") from exc

    if r.status_code != 200:
        raise LoginError(f"token exchange rejected ({r.status_code}): {r.text[:300]}")

    payload = r.json()
    access = payload.get("access_token")
    if not access:
        raise LoginError("no access_token in the token response")

    claims = _decode_jwt_payload(payload.get("id_token") or access)
    sid = secrets.token_urlsafe(24)
    _sessions[sid] = {
        "sid": sid,
        "access_token": access,
        "refresh_token": payload.get("refresh_token"),
        "expires_at": time.time() + int(payload.get("expires_in", 3600)),
        "claims": claims,
        "subject": claims.get("sub") or claims.get("email") or "unknown",
        "name": claims.get("name") or claims.get("preferred_username") or claims.get("email"),
        "email": claims.get("email"),
        "roles": claims.get("roles") or [],
        "history": [],
        "traces": [],
    }
    log.info("signed in: %s", _sessions[sid]["subject"])
    return sid


def get(sid: str | None) -> dict[str, Any] | None:
    if not sid:
        return None
    s = _sessions.get(sid)
    if not s:
        return None
    if s["expires_at"] < time.time():
        # Expired rather than missing. Dropped here so every caller does not
        # have to remember to check.
        _sessions.pop(sid, None)
        return None
    return s


def end(sid: str | None) -> None:
    if sid:
        _sessions.pop(sid, None)


def public_view(s: dict[str, Any]) -> dict[str, Any]:
    """What the browser is allowed to know about its own session.

    Never the access token: it would end up in a page, a screenshot or a
    console log, and it is the one thing here that would let someone act as
    this guest.
    """
    return {
        "subject": s["subject"],
        "name": s["name"],
        "email": s["email"],
        "roles": s["roles"],
        "expires_in": max(0, int(s["expires_at"] - time.time())),
        "claims": {
            k: v
            for k, v in (s.get("claims") or {}).items()
            if k in ("sub", "email", "name", "roles", "iss", "aud", "exp", "iat",
                     "preferred_username", "tier")
        },
    }
