"""The Meridian Hotels page that talks to the Concierge Agent on Agent Manager.

A web app, not an agent. It serves the pages in web/ and makes the one backend
call they need: the browser posts each message to api/chat/<agent>, and this
app calls that agent on Agent Manager.

The agents require a ThunderID token on their endpoints. This app is an
application registered in the Agent Manager environment's ThunderID; it signs
in with its client ID and secret (client credentials) and presents the token.
No API key exists anywhere, and the browser never sees a credential.

This app forwards; it does not route, read or change the conversation. What
the agent does with a message — including handing a booking to the Booking
Agent — happens on Agent Manager.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("agents-chat")

# Public address the agents are served under, e.g.
# https://default-default.agents.<domain>. Each agent is <base>/<name>/chat.
AGENTS_BASE = os.environ.get("AGENTS_BASE", "").rstrip("/")
# The one agent the page talks to. The Booking Agent is not here on purpose: it
# is reached only by the Concierge Agent, over A2A.
AGENTS = {"concierge": "concierge-agent"}

# Refresh this long before the token's stated expiry, so one is never sent
# that expires in flight.
TOKEN_REFRESH_SKEW_S = 60

_token: str | None = None
_token_expires_at = 0.0
_token_lock = threading.Lock()


def _agent_token(force: bool = False) -> str | None:
    """An access token for this application, cached until shortly before it
    expires. None when no client is configured, in which case the agents are
    called without a token (only useful against agents with no endpoint
    security, for local development)."""
    global _token, _token_expires_at
    client_id = os.environ.get("OAUTH_CLIENT_ID")
    client_secret = os.environ.get("OAUTH_CLIENT_SECRET")
    endpoint = os.environ.get("OAUTH_TOKEN_URL")
    if not (client_id and client_secret and endpoint):
        return None
    with _token_lock:
        if not force and _token and time.monotonic() < _token_expires_at:
            return _token
        resp = httpx.post(
            endpoint,
            auth=(client_id, client_secret),
            data={"grant_type": "client_credentials"},
            timeout=20,
        )
        resp.raise_for_status()
        body = resp.json()
        _token = body["access_token"]
        _token_expires_at = time.monotonic() + max(int(body.get("expires_in") or 300) - TOKEN_REFRESH_SKEW_S, 0)
        log.info("obtained an access token for the application")
        return _token


app = FastAPI(title="Meridian Hotels Agents Chat")


class ChatRequest(BaseModel):
    message: str
    session_id: str
    context: dict[str, Any] | None = None


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "agents_base_configured": bool(AGENTS_BASE),
        "identity_configured": bool(os.environ.get("OAUTH_CLIENT_ID")),
    }


@app.post("/api/chat/{agent}")
async def chat(agent: str, req: ChatRequest) -> dict[str, Any]:
    name = AGENTS.get(agent)
    if name is None:
        raise HTTPException(404, "unknown agent")
    if not AGENTS_BASE:
        raise HTTPException(503, "AGENTS_BASE is not configured")
    url = f"{AGENTS_BASE}/{name}/chat"

    async def call(token: str | None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with httpx.AsyncClient(timeout=120) as client:
            return await client.post(url, json=req.model_dump(), headers=headers)

    try:
        token = _agent_token()
        resp = await call(token)
        if resp.status_code == 401 and token:
            # The gateway may reject a token before its stated expiry; get a
            # fresh one once and retry.
            resp = await call(_agent_token(force=True))
    except httpx.HTTPError as e:
        log.warning("call to %s failed: %s", name, e)
        raise HTTPException(502, "the agent could not be reached") from e
    if resp.status_code != 200:
        log.warning("%s answered %s", name, resp.status_code)
        raise HTTPException(resp.status_code if resp.status_code < 500 else 502, "the agent did not answer")
    return resp.json()


# Registered last, so the routes above win. html=True serves index.html for "/".
app.mount("/", StaticFiles(directory="web", html=True), name="static")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8082")))
