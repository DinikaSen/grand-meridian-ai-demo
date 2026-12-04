"""Run all four Meridian MCP servers in one container, one port each.

Four servers, four ports, one process. They are separate *products* in the
hub but a single thing to deploy and keep alive, which is the right trade
for a demo several people run unattended: the catalogue looks like four
independent services because the gateway makes it so, not because there are
four containers to go wrong.

They are run as four uvicorn servers rather than mounted under one app on
one port. Each streamable-HTTP app owns a session manager with its own
lifespan, and composing those under a parent Starlette app is the kind of
detail that works until it doesn't. Four servers keeps each one's lifespan
its own.

## Ports

    8101  Concierge      public hotel information
    8102  Reservations   search open, create_booking gated at the gateway
    8103  Stay           per-guest, requires a forwarded user identity
    8104  Events         meeting and event spaces

## Reachability

These ports are not open to the internet. The VM's security group admits
only 8443, 9643, 9543 and 8090, so the only route to these servers is the
AI Gateway, which is what lets Stay trust the identity it is handed. Do not
publish them.

The MCP SDK's DNS-rebinding protection needs to know the hostnames callers
will use. Set PUBLIC_HOST to a comma-separated list; the gateway and a
local probe do not send the same Host header.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

import concierge
import events
import reservations
import stay

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
)
log = logging.getLogger("meridian-mcp")

BIND = os.environ.get("BIND_HOST", "0.0.0.0")

PUBLIC_HOSTS = [
    h.strip() for h in os.environ.get("PUBLIC_HOST", "localhost").split(",") if h.strip()
]
PUBLIC_SCHEME = os.environ.get("PUBLIC_SCHEME", "http")

SERVERS = [
    ("concierge", concierge.mcp, int(os.environ.get("PORT_CONCIERGE", "8101"))),
    ("reservations", reservations.mcp, int(os.environ.get("PORT_RESERVATIONS", "8102"))),
    ("stay", stay.mcp, int(os.environ.get("PORT_STAY", "8103"))),
    ("events", events.mcp, int(os.environ.get("PORT_EVENTS", "8104"))),
]


def _security(port: int) -> TransportSecuritySettings:
    hosts = [
        *PUBLIC_HOSTS,
        *[f"{h}:{port}" for h in PUBLIC_HOSTS],
        "localhost",
        f"localhost:{port}",
        "127.0.0.1",
        f"127.0.0.1:{port}",
    ]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=[f"{PUBLIC_SCHEME}://{h}" for h in hosts],
    )


# Which web origins may call these servers is the gateway's decision, made by
# the `cors` policy on each MCP proxy. The MCP SDK also checks the Origin
# header itself, against an exact list with no wildcard, so a browser call
# that the gateway had already allowed came back "403 Invalid Origin header".
#
# With this on (the default) the Origin header is dropped before the SDK sees
# it, leaving the gateway as the one place origins are decided. The SDK's Host
# check still runs. That is safe only because nothing but the gateway can
# reach these ports; set it to false if they are ever exposed directly.
ORIGIN_DECIDED_BY_GATEWAY = os.environ.get("ORIGIN_DECIDED_BY_GATEWAY", "true").lower() in (
    "1", "true", "yes",
)


def _without_origin(app):
    """ASGI wrapper that removes the Origin header from HTTP requests."""

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = dict(scope)
            scope["headers"] = [(k, v) for k, v in scope["headers"] if k.lower() != b"origin"]
        await app(scope, receive, send)

    return wrapped


async def _serve(name: str, server, port: int) -> None:
    app = server.streamable_http_app(host=BIND, transport_security=_security(port))
    if ORIGIN_DECIDED_BY_GATEWAY:
        app = _without_origin(app)
    config = uvicorn.Config(
        app,
        host=BIND,
        port=port,
        log_level=os.environ.get("UVICORN_LOG_LEVEL", "info"),
        access_log=os.environ.get("ACCESS_LOG", "").lower() in ("1", "true", "yes"),
    )
    log.info("%s listening on %s:%d/mcp", name, BIND, port)
    await uvicorn.Server(config).serve()


async def main() -> None:
    log.info("public hosts: %s", ", ".join(PUBLIC_HOSTS) or "(none)")
    if stay_debug := os.environ.get("MERIDIAN_ALLOW_DEBUG_USER", ""):
        if stay_debug.lower() in ("1", "true", "yes"):
            log.warning(
                "MERIDIAN_ALLOW_DEBUG_USER is on: callers can name themselves with "
                "X-Meridian-Debug-User. Never run this way behind the gateway."
            )

    async with asyncio.TaskGroup() as tg:
        for name, server, port in SERVERS:
            tg.create_task(_serve(name, server, port))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
