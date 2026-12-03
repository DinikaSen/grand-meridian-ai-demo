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

## Not yet here

**Policies.** The four proxies are defined without any. The policy names and
parameter shapes in the Platform API have not been confirmed against a live
artifact yet — the schema says a policy is `{name, version, params}` with
`version` a major-only string like `v1`, but whether `name` is the manifest's
`mcp-authz` or some other spelling is a guess, and a guess here produces a
proxy that applies cleanly and behaves wrongly.

They go in once one has been created through the Workspace UI and read back
through the API. That is the only way to be sure, and it is cheap.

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
