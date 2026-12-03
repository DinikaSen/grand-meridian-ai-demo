# Gateway artifacts as code

The demo's content — proxies, subscription plans, applications — defined as
files and applied with `apply.py`.

```bash
make artifacts              # apply and deploy
make artifacts-dry          # show what would change
```

## Why

Without this, the demo's content lives only in one SQLite database on one
EC2 instance. `make destroy && make all` would give you a working platform
with an empty gateway, and the repository's promise that the whole thing
rebuilds from source would be false for the only part anyone actually sees.

## What is here

| Directory | Applied to | Notes |
|---|---|---|
| `subscription-plans/` | `/subscription-plans` | Organization-wide, no project |
| `mcp-proxies/` | `/mcp-proxies` | Then deployed to the gateway |

Applied in that order: a plan has to exist before a proxy references it.

## Rules

**Updates, never delete-and-recreate.** Existing artifacts are updated in
place so their IDs stay stable. Moesif events carry the artifact ID, so
recreating a proxy silently breaks drill-through from a Moesif event back to
the gateway for every event already recorded. Bookmarked Portal URLs break
too. If a definition is wrong, fix the file and re-apply.

**Creating is not deploying.** A proxy that exists in the control plane but
has not been deployed to a gateway serves no traffic, and looks fine in the
UI. `apply.py` deploys as part of applying rather than leaving that to a
second step, and warns loudly if no gateway was given.

**`${PRIVATE_IP}` is substituted at apply time**, not committed. The MCP
back end's address changes when the instance is rebuilt, and a definition
holding a stale IP would produce a proxy that is created, deployed and
broken — discovered much later and much further away. An unset placeholder
is a hard error rather than an empty string, for the same reason.

## Reaching the Platform API

It listens on 9243, which the security group does not open. That is
deliberate: the control plane is not a public surface. `apply-artifacts.sh`
opens an SSH tunnel, applies, and closes it again on any exit path.

To run `apply.py` by hand:

```bash
ssh -N -L 9243:localhost:9243 -i ~/.ssh/meridian-vm ubuntu@<vm-ip> &
ADMIN_USERNAME=admin ADMIN_PASSWORD=$(scripts/secret.sh get workspace-admin-password) \
  python3 demo/artifacts/apply.py \
    --base https://localhost:9243 --private-ip 10.x.x.x --gateway meridian-gateway
```

TLS verification is off by default because the tunnel presents the VM's
certificate for its real hostname while you address it as `localhost`. The
transport is an SSH tunnel, already authenticated and encrypted. Pass
`--verify-tls` if you are reaching the API some other way.

## What a real artifact looks like

Read back out of the gateway controller's own database on 2026-12-03, after
the first proxies were created through the Workspace UI. Worth recording,
because guessing any of it produces an artifact that applies cleanly and
behaves wrongly.

**`context` carries the project prefix.** The served path is
`/default/meridian-concierge/mcp`, and `context` is `/default/meridian-concierge`
— not `/meridian-concierge` with the gateway prepending anything. `default`
is the *project* handle; the organization (`meridian`) does not appear in the
path at all.

**Policy names are the build manifest's names, verbatim.** An api-key-auth
policy is stored as:

```json
{"name": "api-key-auth", "params": {"in": "header", "key": "X-API-Key"}, "version": ""}
```

So `mcp-authz`, `pii-masking-regex`, `regex-guardrail` and `prompt-decorator`
are spelled exactly as the manifest spells them. `params` is a flat object.
The Platform API calls the field `policies`; the gateway stores it as
`globalPolicies`.

To read it again after a change:

```bash
scripts/ssh.sh 'docker cp meridian-gateway-gateway-controller-1:/app/data /tmp/gwdata'
# then pull /tmp/gwdata (gateway.db plus its -wal and -shm) and query it
```

The `-wal` file matters — recent writes live there, and copying `gateway.db`
alone gives you a stale picture with no error to tell you so.

## Not yet here

**Policy parameters.** The names are settled; the `params` each guardrail
takes is not. Those go in once one of each has been attached in the UI and
read back the same way.

The policies each proxy is meant to carry:

| Proxy | Policies |
|---|---|
| Concierge | `mcp-ratelimit` |
| Reservations | `mcp-authz` hiding `create_booking` from anonymous callers |
| Stay | `mcp-auth`, `oauth2-token-exchange`, `mcp-authz` on tier and role claims |
| Events | `mcp-ratelimit`, driven by the two subscription plans |

**Applications, subscriptions, and the LLM proxies.** They follow the same
pattern and the same two directories' worth of plumbing; they are not
written yet because the chat agent that consumes them does not exist yet.
