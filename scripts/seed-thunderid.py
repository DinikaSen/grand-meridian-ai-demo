#!/usr/bin/env python3
"""Create the demo's users and roles in ThunderID. Safe to run again.

    THUNDERID_URL=https://<idp-host>:8090 \\
    THUNDERID_CLIENT_ID=... THUNDERID_CLIENT_SECRET=... \\
    DEMO_USER_PASSWORD=... python3 scripts/seed-thunderid.py

`make seed-identity` supplies those from Secrets Manager.

What it makes, and why each matters to the demo:

    alice@meridianhotels.com      no role       a Silver member
    raj@meridianhotels.com        platinum      a Platinum member
    frontdesk@meridianhotels.com  front-desk    hotel staff

The email addresses are the keys of the fixture data in demo/mcp/, so they
are not free to change. Each user's `sub` attribute is set to the same
address, which makes the token's subject readable in the gateway's logs
rather than an opaque id.

The two roles are what the gateway's mcp-authz policy on the Stay proxy
checks: `platinum` unlocks the suite-upgrade tool, `front-desk` the staff
tools. A user without the role is not told "no" by the tool; the tool is
simply not there for them.

The client used here must be allowed ThunderID's `system` permission. The
`resource` value is the built-in System resource server's identifier, which
stays `https://localhost:8090/mcp` whatever the public hostname is
(thunder-id/thunderid issue #5598).
"""

from __future__ import annotations

import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("THUNDERID_URL", "").rstrip("/")
CLIENT_ID = os.environ.get("THUNDERID_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("THUNDERID_CLIENT_SECRET", "")
PASSWORD = os.environ.get("DEMO_USER_PASSWORD", "")
SYSTEM_RESOURCE = os.environ.get("THUNDERID_SYSTEM_RESOURCE", "https://localhost:8090/mcp")

USERS = [
    # email, given name, family name, role (or None)
    ("alice@meridianhotels.com", "Alice", "Fernando", None),
    ("raj@meridianhotels.com", "Raj", "Mehta", "platinum"),
    ("frontdesk@meridianhotels.com", "Sam", "Okonkwo", "front-desk"),
]
ROLES = {
    "platinum": "Meridian Circle Platinum member",
    "front-desk": "Meridian front desk staff",
}


def _tls_context() -> ssl.SSLContext:
    """A verifying TLS context that also works on a python.org macOS install.

    That build ships without a CA bundle wired up, so the default context
    verifies against nothing and every HTTPS call fails. Fall back to the
    system bundle or certifi rather than turning verification off.
    """
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats().get("x509_ca", 0) == 0:
        for candidate in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/cert.pem"):
            if candidate and os.path.exists(candidate):
                ctx.load_verify_locations(candidate)
                return ctx
        try:
            import certifi
            ctx.load_verify_locations(certifi.where())
        except ImportError:
            pass
    return ctx


TLS = _tls_context()


def call(method: str, path: str, token: str | None = None, body=None, form=None, basic=None):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if basic:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{basic[0]}:{basic[1]}".encode()).decode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw[:300]}


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def listing(token: str, path: str, key: str) -> list[dict]:
    status, data = call("GET", f"{path}?limit=100", token)
    if status != 200:
        die(f"GET {path} returned {status}: {json.dumps(data)[:200]}")
    return data.get(key) or []


def main() -> None:
    for name, value in (("THUNDERID_URL", BASE), ("THUNDERID_CLIENT_ID", CLIENT_ID),
                        ("THUNDERID_CLIENT_SECRET", CLIENT_SECRET), ("DEMO_USER_PASSWORD", PASSWORD)):
        if not value:
            die(f"{name} is not set")

    status, tok = call("POST", "/oauth2/token", basic=(CLIENT_ID, CLIENT_SECRET),
                       form={"grant_type": "client_credentials", "scope": "system", "resource": SYSTEM_RESOURCE})
    if status != 200 or "access_token" not in tok:
        die(f"could not get a token ({status}): {json.dumps(tok)[:200]}")
    token = tok["access_token"]

    ous = listing(token, "/organization-units", "organizationUnits")
    ou = next((o["id"] for o in ous if o.get("handle") == "default"), None)
    if not ou:
        die("no organization unit with handle 'default'")

    print("== users")
    existing = {(u.get("attributes") or {}).get("username"): u["id"] for u in listing(token, "/users", "users")}
    user_ids: dict[str, str] = {}
    for email, given, family, _role in USERS:
        if email in existing:
            user_ids[email] = existing[email]
            print(f"   exists   {email}")
            continue
        status, data = call("POST", "/users", token, body={
            "ouId": ou, "type": "Person",
            "attributes": {"username": email, "email": email, "given_name": given, "family_name": family,
                           "name": f"{given} {family}", "sub": email, "password": PASSWORD}})
        if status not in (200, 201):
            die(f"creating {email} failed ({status}): {json.dumps(data)[:200]}")
        user_ids[email] = data["id"]
        print(f"   created  {email}")

    print("== roles")
    roles = {r["name"]: r["id"] for r in listing(token, "/roles", "roles")}
    for name, description in ROLES.items():
        if name in roles:
            print(f"   exists   {name}")
            continue
        status, data = call("POST", "/roles", token,
                            body={"name": name, "description": description, "ouId": ou, "permissions": []})
        if status not in (200, 201):
            die(f"creating role {name} failed ({status}): {json.dumps(data)[:200]}")
        roles[name] = data["id"]
        print(f"   created  {name}")

    print("== role assignments")
    for email, _g, _f, role in USERS:
        if not role:
            continue
        rid, uid = roles[role], user_ids[email]
        status, data = call("GET", f"/roles/{rid}/assignments", token)
        have = {a.get("id") for a in (data.get("assignments") or [])} if status == 200 else set()
        if uid in have:
            print(f"   exists   {email} -> {role}")
            continue
        status, data = call("POST", f"/roles/{rid}/assignments/add", token,
                            body={"assignments": [{"id": uid, "type": "user"}]})
        if status not in (200, 201, 204):
            die(f"assigning {role} to {email} failed ({status}): {json.dumps(data)[:200]}")
        print(f"   assigned {email} -> {role}")

    print("\nok")


if __name__ == "__main__":
    main()
