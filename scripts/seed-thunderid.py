#!/usr/bin/env python3
"""Apply the demo's identity data to ThunderID. Safe to run again.

    THUNDERID_URL=https://<idp-host>:8090 \\
    THUNDERID_CLIENT_ID=... THUNDERID_CLIENT_SECRET=... \\
    GATEWAY_MCP_URL=https://<gateway-host>:8443 \\
    DEMO_USER_PASSWORD_FORMAT='{Name}@...' python3 scripts/seed-thunderid.py

`make seed-identity` supplies those from Secrets Manager.

The data itself is thunderid/demo-resources.yaml, in ThunderID's import
format: three users, two roles, the four MCP proxies as resource servers,
and the applications the sample apps and MCP
tools sign in with. This script sends it to POST /import with upsert, filling
in the secrets as import variables.

Everything keeps a fixed id. A user's id is their email address, which is what
ThunderID puts in the token's `sub`, so the gateway's logs and Moesif show a
readable user. The applications keep fixed client ids, and the two that have a
secret take it from the sample apps' .env files, so re-seeding after a rebuild
needs no change to the apps or to the MCP hub documents. If an .env file has
no secret yet, one is generated and written there (never printed).

Signing in. Normally the script uses the "Meridian Demo Admin" client
(client_credentials), which the import itself creates. On a fresh ThunderID
that client does not exist yet, so for the first run pass an administrator's
access token instead:

    THUNDERID_TOKEN=<token> ... python3 scripts/seed-thunderid.py

The `resource` value is the built-in System resource server's identifier,
which stays `https://localhost:8090/mcp` whatever the public hostname is
(thunder-id/thunderid issue #5598).
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("THUNDERID_URL", "").rstrip("/")
CLIENT_ID = os.environ.get("THUNDERID_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("THUNDERID_CLIENT_SECRET", "")
ADMIN_TOKEN = os.environ.get("THUNDERID_TOKEN", "")
# Each demo user's password, as a format: {Name} is the part of the address
# before the @ with a capital first letter ("Alice"), {name} the same in lower
# case. Kept out of the repository because ThunderID is reachable from the
# internet. DEMO_USER_PASSWORD (one password for everyone) still works.
PASSWORD_FORMAT = os.environ.get("DEMO_USER_PASSWORD_FORMAT", "") or os.environ.get("DEMO_USER_PASSWORD", "")
SYSTEM_RESOURCE = os.environ.get("THUNDERID_SYSTEM_RESOURCE", "https://localhost:8090/mcp")
# Where MCP clients reach the gateway's MCP proxies: https://<gateway-host>:8443
GATEWAY_MCP_URL = os.environ.get("GATEWAY_MCP_URL", "").rstrip("/")
RESOURCES = os.path.join(HERE, "..", "thunderid", "demo-resources.yaml")
ADMIN_ROLE = "Administrator"
ADMIN_APP = "Meridian Demo Admin"

REDIRECT_URIS = [u.strip() for u in os.environ.get(
    "MY_MERIDIAN_REDIRECT_URIS", "http://localhost:8081/callback").split(",") if u.strip()]
APPS = os.path.join(HERE, "..", "demo", "apps")
MY_MERIDIAN_ENV = os.path.join(APPS, "my-meridian", ".env")
CHAT_AGENT_ENV = os.path.join(APPS, "chat-agent", ".env")


def password_for(email: str) -> str:
    local = email.split("@")[0]
    return PASSWORD_FORMAT.replace("{Name}", local.capitalize()).replace("{name}", local)


def env_secret(path: str, key: str) -> str:
    """The secret an app already holds, or a new one written into its .env."""
    text = open(path).read() if os.path.exists(path) else ""
    m = re.search(rf"^{key}=(.+)$", text, flags=re.M)
    if m and m.group(1).strip():
        return m.group(1).strip()
    value = secrets.token_urlsafe(32)
    if re.search(rf"^{key}=.*$", text, flags=re.M):
        text = re.sub(rf"^{key}=.*$", lambda _m: f"{key}={value}", text, flags=re.M)
    else:
        text += f"\n{key}={value}\n"
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text)
    print(f"   wrote a new {key} to {os.path.relpath(path)}; redeploy that app")
    return value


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
                        ("THUNDERID_CLIENT_SECRET", CLIENT_SECRET),
                        ("DEMO_USER_PASSWORD_FORMAT", PASSWORD_FORMAT),
                        ("GATEWAY_MCP_URL", GATEWAY_MCP_URL)):
        if not value:
            die(f"{name} is not set")

    token = ADMIN_TOKEN
    if not token:
        status, tok = call("POST", "/oauth2/token", basic=(CLIENT_ID, CLIENT_SECRET),
                           form={"grant_type": "client_credentials", "scope": "system", "resource": SYSTEM_RESOURCE})
        if status != 200 or "access_token" not in tok:
            die(f"could not get a token ({status}): {json.dumps(tok)[:200]}\n"
                "       on a fresh ThunderID, pass an administrator's token as THUNDERID_TOKEN (see the header)")
        token = tok["access_token"]

    print("== import")
    variables = {
        "PASSWORD_ALICE": password_for("alice@abc.com"),
        "PASSWORD_RAJ": password_for("raj@abc.com"),
        "PASSWORD_FRONTDESK": password_for("frontdesk@meridianhotels.com"),
        "MY_MERIDIAN_CLIENT_SECRET": env_secret(MY_MERIDIAN_ENV, "OIDC_CLIENT_SECRET"),
        "MY_MERIDIAN_REDIRECT_URIS": REDIRECT_URIS,
        "MY_MERIDIAN_LOGOUT_URIS": [u.rsplit("/", 1)[0] + "/" for u in REDIRECT_URIS],
        "CONCIERGE_AGENT_CLIENT_SECRET": env_secret(CHAT_AGENT_ENV, "OAUTH_CLIENT_SECRET"),
        "GATEWAY_MCP_URL": GATEWAY_MCP_URL,
        "ADMIN_CLIENT_ID": CLIENT_ID,
        "ADMIN_CLIENT_SECRET": CLIENT_SECRET,
    }
    status, data = call("POST", "/import", token, body={
        "content": open(RESOURCES).read(), "variables": variables,
        "options": {"upsert": True, "continueOnError": True}})
    results = data.get("results") or []
    for r in results:
        print(f"   {r.get('status', '?'):8} {r.get('operation', ''):7} {r.get('resourceType')}: "
              f"{r.get('resourceName') or r.get('resourceId')}"
              + (f"  ({json.dumps(r.get('error') or r.get('message'))[:200]})" if r.get("status") != "success" else ""))
    if status != 200 or any(r.get("status") != "success" for r in results) or not results:
        die(f"import did not fully succeed ({status}): {json.dumps(data.get('summary') or data)[:300]}")

    # The admin client can only use the management API once it holds the
    # Administrator role. The role is ThunderID's own, so it is not redefined
    # in the import file; the client is added to it here.
    print("== admin client")
    roles = {r["name"]: r["id"] for r in listing(token, "/roles", "roles")}
    apps = {a["name"]: a["id"] for a in listing(token, "/applications", "applications")}
    rid, aid = roles.get(ADMIN_ROLE), apps.get(ADMIN_APP)
    if not (rid and aid):
        die(f"could not find the {ADMIN_ROLE} role or the {ADMIN_APP} application")
    status, data = call("GET", f"/roles/{rid}/assignments", token)
    have = {a.get("id") for a in (data.get("assignments") or [])} if status == 200 else set()
    if aid in have:
        print(f"   exists   {ADMIN_APP} -> {ADMIN_ROLE}")
    else:
        status, data = call("POST", f"/roles/{rid}/assignments/add", token,
                            body={"assignments": [{"id": aid, "type": "app"}]})
        if status not in (200, 201, 204):
            die(f"giving {ADMIN_APP} the {ADMIN_ROLE} role failed ({status}): {json.dumps(data)[:300]}")
        print(f"   assigned {ADMIN_APP} -> {ADMIN_ROLE}")

    print("\nok")


if __name__ == "__main__":
    main()
