#!/usr/bin/env python3
"""Generate the MCP hub upload kits from the live gateway proxies.

    pip install "mcp[cli]>=2.3.0" pyyaml
    python3 generate.py [--gateway https://host:8443]

For each Meridian MCP proxy this calls `tools/list` THROUGH THE GATEWAY and
writes `<handle>-definition.yaml`, the file the API Portal's
"Add MCP Server" form takes as its definition. Generated rather than written
by hand so the catalogue always matches what the gateway actually advertises:
a tool name typed from memory is a tool the server does not have.

Tool descriptions are the servers' own docstrings (demo/mcp/*.py), so the
place to improve what an agent reads in the hub is there, then re-run this.

Works while the proxies accept anonymous calls. Once `mcp-auth` is attached,
pass a bearer token with --token.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import sys
from pathlib import Path

import httpx2
import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

HERE = Path(__file__).resolve().parent
PROXIES = ["meridian-concierge", "meridian-reservations", "meridian-stay", "meridian-events-and-venues"]


class _Literal(str):
    """A string dumped as a YAML block scalar, so docstrings stay readable."""


def _literal(dumper, data):
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")


yaml.add_representer(_Literal, _literal)


async def tools_of(url: str, token: str | None) -> list[dict]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=120)) as hc:
        async with streamable_http_client(url, http_client=hc) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                result = await s.list_tools()
    out = []
    for t in result.tools:
        # cleandoc removes the Python docstring's indentation, which would
        # otherwise show up as a stray code block in the portal.
        desc = inspect.cleandoc(t.description or "")
        out.append(
            {
                "type": "TOOL",
                "name": t.name,
                "description": _Literal(desc) if "\n" in desc else desc,
                # outputSchema is left out, as in the portal's existing entries.
                "inputSchema": dict(t.input_schema or {"type": "object", "properties": {}}),
            }
        )
    return out


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gateway", default="https://meridian-ai-gateway.choreolabsdemos.com:8443")
    ap.add_argument("--project", default="default")
    ap.add_argument("--token", default=None)
    args = ap.parse_args()

    for handle in PROXIES:
        url = f"{args.gateway}/{args.project}/{handle}/mcp"
        try:
            tools = await tools_of(url, args.token)
        except Exception as exc:
            print(f"FAILED {handle}: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        path = HERE / f"{handle}-definition.yaml"
        path.write_text(yaml.dump(tools, sort_keys=False, allow_unicode=True, width=100))
        print(f"{handle:28} {len(tools):2} tools -> {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
