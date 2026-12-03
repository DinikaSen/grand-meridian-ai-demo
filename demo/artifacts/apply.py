#!/usr/bin/env python3
"""Apply the demo's gateway artifacts from the YAML files beside this script.

Why this exists: without it the demo's content — the proxies, the plans, the
applications — lives only in one SQLite database on one EC2 instance. Run
`make destroy && make all` and you get a working platform with an empty
gateway. That would undo the point of the rest of the repository, which is
that the whole demo can be rebuilt from source.

So the artifacts are files, and this applies them. It is idempotent: run it
as often as you like. Existing artifacts are updated in place, which keeps
their IDs stable so Moesif's drill-through and any bookmarked Portal URLs
keep working.

## Reaching the Platform API

The Platform API listens on 9243 and the security group does not open that
port, deliberately. Open a tunnel first:

    ssh -N -L 9243:localhost:9243 -i ~/.ssh/meridian-vm ubuntu@<vm-ip>

then run this against https://localhost:9243. `scripts/apply-artifacts.sh`
does the tunnel, the credentials and the run for you.

## Order

Subscription plans, then proxies, then deployment to the gateway. A proxy
that is created but not deployed exists in the control plane and answers
nothing, which is a confusing state to leave a demo in, so deployment is
part of applying rather than a separate step.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent

# Artifact kinds, in the order they must be applied.
KINDS = [
    ("subscription-plans", "/subscription-plans", "subscription plan"),
    ("mcp-proxies", "/mcp-proxies", "MCP proxy"),
]


class ApiError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------


def _ctx(verify: bool) -> ssl.SSLContext:
    if verify:
        return ssl.create_default_context()
    # The tunnel presents the VM's certificate for its real hostname while we
    # address it as localhost, so the name will not match. The transport is an
    # SSH tunnel, which is already authenticated and encrypted.
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


class Client:
    def __init__(self, base: str, token: str, verify: bool, dry_run: bool):
        self.base = base.rstrip("/")
        self.token = token
        self.ctx = _ctx(verify)
        self.dry_run = dry_run

    def request(self, method: str, path: str, body: Any = None, params: dict | None = None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/json")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=30) as r:
                raw = r.read().decode() or "{}"
                return r.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            try:
                return e.code, json.loads(raw)
            except json.JSONDecodeError:
                return e.code, {"raw": raw[:600]}
        except urllib.error.URLError as e:
            raise ApiError(
                f"cannot reach {self.base} ({e.reason}). Is the SSH tunnel open?"
            ) from e


def get_token(base: str, verify: bool) -> str:
    """Obtain a Platform API access token.

    PLATFORM_TOKEN short-circuits this entirely, which is the escape hatch if
    the grant below turns out not to match a future build.
    """
    if os.environ.get("PLATFORM_TOKEN"):
        return os.environ["PLATFORM_TOKEN"]

    client_id = os.environ.get("PLATFORM_CLIENT_ID") or os.environ.get("ADMIN_USERNAME", "admin")
    client_secret = os.environ.get("PLATFORM_CLIENT_SECRET") or os.environ.get("ADMIN_PASSWORD", "")
    if not client_secret:
        raise ApiError(
            "no credentials: set PLATFORM_TOKEN, or PLATFORM_CLIENT_ID and "
            "PLATFORM_CLIENT_SECRET, or ADMIN_USERNAME and ADMIN_PASSWORD."
        )

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
    req = urllib.request.Request(base.rstrip("/") + "/oauth2/token", data=body, method="POST")
    req.add_header("Authorization", f"Basic {basic}")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, context=_ctx(verify), timeout=30) as r:
            payload = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ApiError(
            f"token request rejected ({e.code}): {e.read().decode()[:300]}"
        ) from e
    except urllib.error.URLError as e:
        raise ApiError(f"cannot reach the token endpoint ({e.reason}).") from e

    token = payload.get("access_token")
    if not token:
        raise ApiError(f"token response had no access_token: {json.dumps(payload)[:300]}")
    return token


# --------------------------------------------------------------------------
# Definitions
# --------------------------------------------------------------------------


def substitute(value: Any, env: dict[str, str]) -> Any:
    """Expand ${NAME} placeholders, failing loudly on an unset one.

    A silently empty upstream URL produces a proxy that is created, deployed
    and broken, which is discovered much later and much further away.
    """
    if isinstance(value, str):
        out = value
        for name, repl in env.items():
            out = out.replace("${" + name + "}", repl)
        if "${" in out:
            missing = out[out.index("${") + 2 : out.index("}", out.index("${"))]
            raise ApiError(f"{missing} is not set but is referenced in a definition")
        return out
    if isinstance(value, dict):
        return {k: substitute(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, env) for v in value]
    return value


def load(kind_dir: str, env: dict[str, str]) -> list[dict[str, Any]]:
    d = HERE / kind_dir
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.yaml")):
        doc = yaml.safe_load(f.read_text())
        if not doc:
            continue
        doc = substitute(doc, env)
        doc["_source"] = f.name
        out.append(doc)
    return out


# --------------------------------------------------------------------------
# Apply
# --------------------------------------------------------------------------


def apply_kind(c: Client, kind_dir: str, path: str, label: str, project: str) -> list[str]:
    items = load(kind_dir, c_env)
    if not items:
        return []

    params = {"projectId": project} if kind_dir != "subscription-plans" else None
    status, existing = c.request("GET", path, params=params)
    if status >= 400:
        raise ApiError(f"listing {label}s failed ({status}): {json.dumps(existing)[:300]}")
    known = {
        i.get("id")
        for i in (existing.get("list") or existing.get("items") or existing.get("data") or [])
        if isinstance(i, dict)
    }

    applied = []
    for item in items:
        src = item.pop("_source")
        if kind_dir != "subscription-plans":
            item.setdefault("projectId", project)
        ident = item["id"]

        if ident in known:
            verb, method, target = "update", "PUT", f"{path}/{ident}"
        else:
            verb, method, target = "create", "POST", path

        if c.dry_run:
            print(f"   would {verb:6} {label} {ident}  ({src})")
            applied.append(ident)
            continue

        status, resp = c.request(method, target, body=item)
        if status in (200, 201):
            print(f"   {verb}d {label} {ident}")
            applied.append(ident)
        elif status == 409:
            # Raced, or listing paginated past it. Fall back to an update.
            status, resp = c.request("PUT", f"{path}/{ident}", body=item)
            if status in (200, 201):
                print(f"   updated {label} {ident}")
                applied.append(ident)
            else:
                raise ApiError(f"{label} {ident} failed ({status}): {json.dumps(resp)[:300]}")
        else:
            raise ApiError(f"{label} {ident} {verb} failed ({status}): {json.dumps(resp)[:400]}")
    return applied


def deploy(c: Client, path: str, ids: list[str], gateway: str, label: str) -> None:
    for ident in ids:
        if c.dry_run:
            print(f"   would deploy {label} {ident} -> {gateway}")
            continue
        status, resp = c.request(
            "POST",
            f"{path}/{ident}/deployments",
            body={"name": "current", "base": "current", "gatewayId": gateway},
        )
        if status in (200, 201):
            print(f"   deployed {label} {ident} -> {gateway} ({resp.get('status', '?')})")
        elif status == 409:
            print(f"   {label} {ident} already deployed")
        else:
            raise ApiError(f"deploying {ident} failed ({status}): {json.dumps(resp)[:400]}")


c_env: dict[str, str] = {}


def main() -> int:
    global c_env
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base", default=os.environ.get("PLATFORM_API", "https://localhost:9243"))
    p.add_argument("--project", default=os.environ.get("PROJECT_ID", "default-project"))
    p.add_argument("--gateway", default=os.environ.get("GATEWAY_ID", ""))
    p.add_argument("--private-ip", default=os.environ.get("PRIVATE_IP", ""))
    p.add_argument("--verify-tls", action="store_true", help="verify the certificate (not through a tunnel)")
    p.add_argument("--dry-run", action="store_true", help="show what would change and stop")
    p.add_argument("--no-deploy", action="store_true", help="apply definitions but do not deploy")
    args = p.parse_args()

    if not args.private_ip:
        print("--private-ip (or PRIVATE_IP) is required: it is the MCP back end's address", file=sys.stderr)
        return 2
    c_env = {"PRIVATE_IP": args.private_ip}

    try:
        token = "dry-run" if args.dry_run and os.environ.get("SKIP_AUTH") else get_token(args.base, args.verify_tls)
        c = Client(args.base, token, args.verify_tls, args.dry_run)

        print(f"== {args.base}  project={args.project}")
        proxy_ids: list[str] = []
        for kind_dir, path, label in KINDS:
            print(f"-- {label}s")
            ids = apply_kind(c, kind_dir, path, label, args.project)
            if kind_dir == "mcp-proxies":
                proxy_ids = ids

        if proxy_ids and not args.no_deploy:
            if not args.gateway:
                print("\n!! --gateway not set, so nothing was deployed. The proxies exist in the")
                print("   control plane but serve no traffic until they are deployed.")
                return 1
            print("-- deployments")
            deploy(c, "/mcp-proxies", proxy_ids, args.gateway, "MCP proxy")

        print("\nok")
        return 0
    except ApiError as e:
        print(f"\nerror: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
