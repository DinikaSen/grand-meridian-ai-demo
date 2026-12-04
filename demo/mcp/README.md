# Meridian MCP servers

Four MCP servers for the demo's hotel chain, in one container.

| Port | Server | Tools | Identity | Consumed by |
|---|---|---|---|---|
| 8101 | `meridian-concierge` | 5 | anonymous | Chat agent |
| 8102 | `meridian-reservations` | 4 | anonymous | Chat agent |
| 8103 | `meridian-stay` | 12 | **requires a user token** | Identity app |
| 8104 | `meridian-events` | 6 | anonymous | nobody, deliberately |

All four are published as separate MCP proxies in the hub. Four products,
one process: the gateway is what makes them look like independent services,
and a demo that several people run unattended has one container to keep
alive rather than four.

Events & Venues is consumed by neither sample app on purpose. It is the
entry an external agent finds in the catalogue that the demo's own apps did
not already have, which is what makes the hub visibly a catalogue rather
than a list of this demo's dependencies.

## The two things worth understanding

**`create_booking` is a real tool on the Reservations server.** Nothing in
the code hides it. The gateway decides who may see and call it with
`mcp-authz`, so an anonymous caller is told it does not exist and a caller
with a user token gets it. Detach the policy and the tool appears, with no
change here. That is the demo beat — search is open, booking needs a user,
and the gateway is what enforces the difference.

**Stay checks ownership itself, as well as at the gateway.** The gateway
decides which *tools* a caller sees, from the tier and role claims in the
ThunderID token. This server independently refuses any booking that does
not belong to the caller. Not redundancy for its own sake: a demo that
leaks another guest's booking the moment a policy is detached would teach
the wrong lesson about what a gateway is for.

Both layers are exercised by the smoke test below.

## Identity

Only Stay needs it. It reads the end user the gateway authenticated — from
a forwarded header, falling back to the claims in the forwarded bearer
token. It verifies nothing, because `mcp-auth` at the gateway already did,
and because the only route to these ports is through the gateway: they bind
to the VM's private interface and the security group admits only 8443,
9643, 9543 and 8090.

The exact header `mcp-auth` forwards has not yet been pinned against a live
call, so `identity.py` tries a list of candidates and then the bearer token.
Once confirmed, set `MERIDIAN_USER_HEADERS` to just that header.

When Stay cannot resolve a caller it returns the header *names* it saw and
never their values, so a demo can be debugged from the tool's own output
without a bearer token appearing on screen.

## Seeded identities

Created by `scripts/seed-thunderid.sh`. The `sub` claim is the email.

| Subject | Who | Tier / role |
|---|---|---|
| `alice@meridianhotels.com` | Alice Fernando | Silver |
| `raj@meridianhotels.com` | Raj Mehta | Platinum |
| `frontdesk@meridianhotels.com` | Sam Okonkwo | Front desk staff |

Alice and Raj show *same tools, different data*. Front desk shows
*different tools entirely*.

Nothing is persisted. Writes mutate in-process dicts and are lost on
restart, so every container start is a clean slate and no one inherits the
last demo's state.

## Running it

```bash
docker build -t meridian-mcp:latest .

docker run -d --name meridian-mcp --restart unless-stopped \
  -p 127.0.0.1:8101-8104:8101-8104 \
  -e "PUBLIC_HOST=<private-ip>,<private-ip>:8101,<private-ip>:8102,<private-ip>:8103,<private-ip>:8104" \
  -e PUBLIC_SCHEME=http \
  meridian-mcp:latest
```

`PUBLIC_HOST` feeds the MCP SDK's DNS-rebinding protection, which needs to
know every hostname a caller might send as `Host`. The gateway and a local
probe do not agree on it, hence the list.

### Environment

| Variable | Default | Purpose |
|---|---|---|
| `PUBLIC_HOST` | `localhost` | Comma-separated allowed Host values |
| `PUBLIC_SCHEME` | `http` | Scheme for allowed origins |
| `PORT_CONCIERGE` … `PORT_EVENTS` | 8101–8104 | Port per server |
| `BIND_HOST` | `0.0.0.0` | Bind address |
| `ORIGIN_DECIDED_BY_GATEWAY` | `true` | Drop the Origin header before the MCP SDK checks it, so the gateway's `cors` policy is the one place web origins are allowed. Needed for browser clients such as the portal's try-out |
| `MERIDIAN_USER_HEADERS` | see `identity.py` | Headers to read the user from |
| `MERIDIAN_SUBJECT_CLAIMS` | `sub,email,preferred_username,username` | Token claims to try |
| `MERIDIAN_ALLOW_DEBUG_USER` | off | Lets a caller name themselves with `X-Meridian-Debug-User` |
| `ACCESS_LOG` | off | uvicorn access logging |

`MERIDIAN_ALLOW_DEBUG_USER` exists so the servers can be driven directly
during development without the gateway and ThunderID in the path. It makes
identity a request header anyone can set. **Never enable it behind the
gateway** — the startup log warns when it is on.

## Smoke test

With the servers running locally and `MERIDIAN_ALLOW_DEBUG_USER=1`, these
are the cases that must hold:

| Case | Expected |
|---|---|
| Stay called with no identity | refused, lists header names only |
| Alice lists her bookings | 2 bookings, both hers |
| Alice requests a suite upgrade | refused — Platinum benefit |
| Raj requests a suite upgrade | accepted |
| Alice modifies Raj's booking by code | refused, same message as "not found" |
| Front desk calls `find_booking` | returns any booking |
| Alice calls `find_booking` | refused — staff only |

The refusal for another guest's booking is deliberately identical to the
one for a code that does not exist. Telling a caller that a code is real
but belongs to someone else is itself a leak.
