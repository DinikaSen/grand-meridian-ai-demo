"""Resolving the calling end user from what the gateway forwards.

Only the Stay server needs this. Concierge, Reservations and Events are
anonymous by design — nothing they return varies by caller.

## Trust model

This module does not verify anything, and must not be reached directly.

The AI Gateway sits in front and runs `mcp-auth`, which validates the end
user's token against ThunderID before the request is proxied here. By the
time a request arrives, authentication has already happened; this module's
only job is to read the identity the gateway decided on. Decoding a JWT
payload without checking its signature is therefore correct here and would
be a serious bug anywhere the gateway is not in the path.

What keeps that true is the network: the MCP back end binds to the VM's
private interface and the security group does not open its ports. The only
route to it is through the gateway.

## Which header

`mcp-auth` can be configured to pass the identity on in more than one way and
the exact header has not been pinned down against a live call yet, so this
reads a list of candidates in order and falls back to decoding the forwarded
bearer token. Set MERIDIAN_USER_HEADERS to override the list once the live
behaviour is confirmed.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from typing import Any, Mapping

# Candidate headers, most specific first. Overridable so the list can be
# pinned to whatever the gateway actually sends without a rebuild.
DEFAULT_USER_HEADERS = [
    "x-wso2-user",
    "x-wso2-end-user",
    "x-meridian-user",
    "x-authenticated-user",
    "x-user-id",
    "x-jwt-sub",
]

USER_HEADERS = [
    h.strip().lower()
    for h in os.environ.get("MERIDIAN_USER_HEADERS", ",".join(DEFAULT_USER_HEADERS)).split(",")
    if h.strip()
]

# Claims to try, in order, when falling back to the forwarded bearer token.
SUBJECT_CLAIMS = [
    c.strip()
    for c in os.environ.get("MERIDIAN_SUBJECT_CLAIMS", "sub,email,preferred_username,username").split(",")
    if c.strip()
]

# When set, a caller may name themselves with X-Meridian-Debug-User. Intended
# for driving the MCP server directly during development, never with the
# gateway in front. Off unless explicitly enabled.
ALLOW_DEBUG_USER = os.environ.get("MERIDIAN_ALLOW_DEBUG_USER", "").lower() in ("1", "true", "yes")


def _decode_jwt_payload(token: str) -> dict[str, Any] | None:
    """Return a JWT's payload without verifying it. See the trust model above."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return None


def _normalise(headers: Mapping[str, str] | None) -> dict[str, str]:
    if not headers:
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items()}


def resolve_subject(headers: Mapping[str, str] | None) -> str | None:
    """Return the end user's subject, or None if the gateway sent no identity.

    Tries the configured headers first, then the `Authorization` bearer
    token's claims.
    """
    h = _normalise(headers)

    if ALLOW_DEBUG_USER and h.get("x-meridian-debug-user"):
        return h["x-meridian-debug-user"].strip()

    for name in USER_HEADERS:
        value = h.get(name, "").strip()
        if value:
            return value

    auth = h.get("authorization", "")
    if auth.lower().startswith("bearer "):
        claims = _decode_jwt_payload(auth[7:].strip())
        if claims:
            for claim in SUBJECT_CLAIMS:
                value = claims.get(claim)
                if isinstance(value, str) and value.strip():
                    return value.strip()

    return None


def resolve_candidates(headers: Mapping[str, str] | None) -> list[str]:
    """Every identifier the gateway forwarded for the caller, most specific first.

    An identity provider's `sub` is often an opaque id rather than an email
    address (ThunderID's is), while this demo's fixture data is keyed by
    email. Returning all of the caller's identifiers lets the Stay server
    match on whichever one it knows, instead of depending on which claim a
    given provider happens to put the email in.
    """
    h = _normalise(headers)
    out: list[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str) and value.strip() and value.strip() not in out:
            out.append(value.strip())

    if ALLOW_DEBUG_USER:
        add(h.get("x-meridian-debug-user"))
    for name in USER_HEADERS:
        add(h.get(name))

    # With mcp-auth's forwardToken on, the gateway passes the caller's token
    # upstream in x-forwarded-authorization; without the policy the client's
    # own Authorization header arrives as sent. Read whichever is there.
    for header in ("x-forwarded-authorization", "authorization"):
        raw = h.get(header, "").strip()
        token = raw[7:].strip() if raw.lower().startswith("bearer ") else raw
        claims = _decode_jwt_payload(token) if token else None
        for claim in SUBJECT_CLAIMS:
            add((claims or {}).get(claim))
    return out


def no_identity_error(headers: Mapping[str, str] | None) -> dict[str, Any]:
    """The error a tool returns when it could not tell who is calling.

    Lists the header *names* that arrived, never their values, so a demo can
    be debugged from the tool's own output without putting a bearer token on
    screen in front of an audience.
    """
    return {
        "error": (
            "No end-user identity was forwarded with this request. These tools act "
            "on behalf of a signed-in guest, so the gateway must be configured with "
            "mcp-auth and the caller must present a user token."
        ),
        "headers_seen": sorted(_normalise(headers).keys()),
        "headers_checked": USER_HEADERS,
    }
