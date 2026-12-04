#!/usr/bin/env python3
"""Create the demo's users and roles in ThunderID. Safe to run again.

    THUNDERID_URL=https://<idp-host>:8090 \\
    THUNDERID_CLIENT_ID=... THUNDERID_CLIENT_SECRET=... \\
    DEMO_USER_PASSWORD_FORMAT='{Name}@...' python3 scripts/seed-thunderid.py

`make seed-identity` supplies those from Secrets Manager.

What it makes, and why each matters to the demo:

    alice@abc.com                 no role       a Silver member (a guest)
    raj@abc.com                   platinum      a Platinum member (a guest)
    frontdesk@meridianhotels.com  front-desk    hotel staff

Guests are on an outside domain and staff on the hotel's own, as they would
be in life.

The email addresses are the keys of the fixture data in demo/mcp/, so they
are not free to change. Each user's `sub` attribute is set to the same
address, which makes the token's subject readable in the gateway's logs
rather than an opaque id.

The two roles are what the gateway's mcp-authz policy on the Stay proxy
checks: `platinum` unlocks the suite-upgrade tool, `front-desk` the staff
tools. A user without the role is not told "no" by the tool; the tool is
simply not there for them.

It also creates the sign-in application for the My Meridian sample app
("My Meridian Web": authorization code with PKCE, a client secret, and email
and roles in the access token so the gateway can check them). ThunderID
returns a client secret only once, at creation, so the script writes the new
client id and secret straight into demo/apps/my-meridian/.env and never
prints the secret. If the application already exists it is left alone.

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
# Each demo user's password, as a format: {Name} is the part of the address
# before the @ with a capital first letter ("Alice"), {name} the same in lower
# case. Kept out of the repository because ThunderID is reachable from the
# internet. DEMO_USER_PASSWORD (one password for everyone) still works.
PASSWORD_FORMAT = os.environ.get("DEMO_USER_PASSWORD_FORMAT", "") or os.environ.get("DEMO_USER_PASSWORD", "")


def password_for(email: str) -> str:
    local = email.split("@")[0]
    return PASSWORD_FORMAT.replace("{Name}", local.capitalize()).replace("{name}", local)
SYSTEM_RESOURCE = os.environ.get("THUNDERID_SYSTEM_RESOURCE", "https://localhost:8090/mcp")

USERS = [
    # email, given name, family name, role (or None)
    ("alice@abc.com", "Alice", "Fernando", None),
    ("raj@abc.com", "Raj", "Mehta", "platinum"),
    ("frontdesk@meridianhotels.com", "Sam", "Okonkwo", "front-desk"),
]
APP_NAME = "My Meridian Web"
REDIRECT_URIS = [u.strip() for u in os.environ.get(
    "MY_MERIDIAN_REDIRECT_URIS", "http://localhost:8081/callback").split(",") if u.strip()]
# Claims put in the tokens. `roles` and `email` in the ACCESS token are what
# the gateway's mcp-authz policy and the Stay server read.
TOKEN_ATTRIBUTES = ["email", "name", "given_name", "family_name", "roles"]
APP_ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "demo", "apps", "my-meridian", ".env")

ROLES = {
    "platinum": "My Meridian Platinum member",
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
                        ("THUNDERID_CLIENT_SECRET", CLIENT_SECRET),
                        ("DEMO_USER_PASSWORD_FORMAT", PASSWORD_FORMAT)):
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
                           "name": f"{given} {family}", "sub": email, "password": password_for(email)}})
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

    print("== sign-in application")
    apps = {a["name"]: a for a in listing(token, "/applications", "applications")}
    if APP_NAME in apps:
        # The application exists; make sure it accepts every sign-in address
        # asked for (the local one and, once deployed, the VM's).
        status, full = call("GET", f"/applications/{apps[APP_NAME]['id']}", token)
        cfg = (full.get("inboundAuthConfig") or [{}])[0].get("config") or {}
        have = list(cfg.get("redirectUris") or [])
        missing = [u for u in REDIRECT_URIS if u not in have]
        if status == 200 and missing:
            cfg["redirectUris"] = have + missing
            post = list(cfg.get("postLogoutRedirectUris") or [])
            cfg["postLogoutRedirectUris"] = post + [u.rsplit("/", 1)[0] + "/" for u in missing
                                                    if u.rsplit("/", 1)[0] + "/" not in post]
            status, data = call("PUT", f"/applications/{apps[APP_NAME]['id']}", token, body=full)
            if status not in (200, 204):
                die(f"adding redirect URIs to {APP_NAME} failed ({status}): {json.dumps(data)[:300]}")
            print(f"   updated  {APP_NAME}: added {', '.join(missing)}")
        else:
            print(f"   exists   {APP_NAME} (client id {apps[APP_NAME].get('clientId')})")
    else:
        flows = {a.get("authFlowId") for a in apps.values() if a.get("name") != "Console" and a.get("authFlowId")}
        body = {
            "name": APP_NAME,
            "description": "Sign-in for the My Meridian sample app",
            "ouId": ou,
            "type": "browser",
            "allowedUserTypes": ["Person"],
            "inboundAuthConfig": [{"type": "oauth2", "config": {
                "redirectUris": REDIRECT_URIS,
                "postLogoutRedirectUris": [u.rsplit("/", 1)[0] + "/" for u in REDIRECT_URIS],
                "grantTypes": ["authorization_code", "refresh_token"],
                "responseTypes": ["code"],
                "tokenEndpointAuthMethod": "client_secret_basic",
                "pkceRequired": True,
                "publicClient": False,
                "token": {
                    "accessToken": {"userConfig": {"validityPeriod": 3600, "attributes": TOKEN_ATTRIBUTES}},
                    "idToken": {"validityPeriod": 3600, "userAttributes": TOKEN_ATTRIBUTES},
                    "refreshToken": {"validityPeriod": 86400},
                },
                "userInfo": {"responseType": "JSON", "userAttributes": TOKEN_ATTRIBUTES},
                "scopeClaims": {"email": ["email"], "profile": ["name", "family_name", "given_name"],
                                "roles": ["roles"]},
            }}],
        }
        if len(flows) == 1:
            body["authFlowId"] = flows.pop()
        status, data = call("POST", "/applications", token, body=body)
        if status not in (200, 201):
            die(f"creating {APP_NAME} failed ({status}): {json.dumps(data)[:400]}")
        cfg = (data.get("inboundAuthConfig") or [{}])[0].get("config") or {}
        client_id = cfg.get("clientId") or data.get("clientId")
        client_secret = cfg.get("clientSecret") or data.get("clientSecret")
        print(f"   created  {APP_NAME} (client id {client_id})")
        if not client_secret:
            print("   !! no client secret came back; regenerate one in the console")
        elif os.path.exists(APP_ENV_FILE):
            import re
            text = open(APP_ENV_FILE).read()
            for key, value in (("OIDC_CLIENT_ID", client_id), ("OIDC_CLIENT_SECRET", client_secret)):
                if re.search(rf"^{key}=.*$", text, flags=re.M):
                    text = re.sub(rf"^{key}=.*$", lambda m: f"{key}={value}", text, flags=re.M)
                else:
                    text += f"\n{key}={value}\n"
            with open(APP_ENV_FILE, "w") as f:
                f.write(text)
            os.chmod(APP_ENV_FILE, 0o600)
            print("   wrote the client id and secret to demo/apps/my-meridian/.env")
        else:
            out = os.path.abspath(APP_ENV_FILE) + ".oidc"
            with open(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.write(f"OIDC_CLIENT_ID={client_id}\nOIDC_CLIENT_SECRET={client_secret}\n")
            print(f"   wrote the client id and secret to {out} (copy them into .env)")

    # The public concierge app signs nobody in, but once the MCP proxies carry
    # mcp-auth it still has to say which application is calling. This is that
    # application's own identity: client credentials, no user.
    print("== concierge app identity")
    agent_name = "Meridian Concierge Agent"
    agent_env = os.path.join(os.path.dirname(APP_ENV_FILE), "..", "chat-agent", ".env")
    apps = {a["name"]: a for a in listing(token, "/applications", "applications")}
    if agent_name in apps:
        print(f"   exists   {agent_name} (client id {apps[agent_name].get('clientId')})")
    else:
        body = {
            "name": agent_name,
            "description": "The public Meridian concierge chat agent, calling MCP servers as itself",
            "ouId": ou,
            "type": "m2m",
            "inboundAuthConfig": [{"type": "oauth2", "config": {
                "grantTypes": ["client_credentials"],
                "tokenEndpointAuthMethod": "client_secret_basic",
                "publicClient": False,
            }}],
        }
        status, data = call("POST", "/applications", token, body=body)
        if status not in (200, 201):
            die(f"creating {agent_name} failed ({status}): {json.dumps(data)[:400]}")
        cfg = (data.get("inboundAuthConfig") or [{}])[0].get("config") or {}
        cid, secret = cfg.get("clientId") or data.get("clientId"), cfg.get("clientSecret") or data.get("clientSecret")
        print(f"   created  {agent_name} (client id {cid})")
        if secret and os.path.exists(agent_env):
            import re
            text = open(agent_env).read()
            for key, value in (("OAUTH_TOKEN_URL", BASE + "/oauth2/token"), ("OAUTH_CLIENT_ID", cid), ("OAUTH_CLIENT_SECRET", secret)):
                if re.search(rf"^{key}=.*$", text, flags=re.M):
                    text = re.sub(rf"^{key}=.*$", lambda m: f"{key}={value}", text, flags=re.M)
                else:
                    text += f"\n{key}={value}\n"
            with open(agent_env, "w") as f:
                f.write(text)
            os.chmod(agent_env, 0o600)
            print("   wrote the token URL, client id and secret to demo/apps/chat-agent/.env")
        else:
            print("   !! could not store the client secret; regenerate one in the console")

    print("\nok")


if __name__ == "__main__":
    main()
