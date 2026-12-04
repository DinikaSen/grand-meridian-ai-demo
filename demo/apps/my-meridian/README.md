# My Meridian

The signed-in half of the demo. A guest signs in with ThunderID and asks
about their own bookings, points and preferences.

```bash
cp .env.example .env     # fill in the OIDC client and LLM key
pip install -r requirements.txt
./run.sh                 # http://localhost:8081
```

Separate from the chat agent on purpose. Login adds setup and a failure mode
to every demo, and the simple story has to work every time — so it lives
here, where it is the point rather than an obstacle.

## The credential that is deliberately absent

This app holds an OIDC client for ThunderID and a subscription key for its
own LLM proxy. **That is all.** It holds nothing that can read a booking.

When it calls the Stay MCP it forwards the guest's own access token, and the
gateway exchanges that for a downstream token scoped to that guest. Breach
this app and you get an OIDC client, not a key that reads every reservation
in the chain.

That is the argument for putting a gateway in the path, and it is much
easier to show than to say.

## Pages

It is meant to read as the same hotel website after signing in, not as a
second application: same styling as the public site, same concierge widget.

| Path | What it is |
|---|---|
| `/` | Signed out: the sign-in page. Signed in: the account page — stays, points, tier benefits and preferences, each fetched from the Stay MCP proxy with the guest's own token. For a front-desk user the same page becomes a booking look-up. |
| `/demo` | The presenter view: the chat on the left; on the right, who the gateway sees, the tools that person can reach, the policies attached, and a card per turn. |

The concierge widget says who it is acting as and how many tools that person
has. "Inspect at the gateway" opens `/demo` on the same conversation.

## What to show

The **tool count** (in the widget's strip and at the top of `/demo`) is the demo's sharpest moment.
Sign in as one person, note the number, sign in as another, note it again.
No chat turn needed — the list comes from the gateway, scoped to the claims
in the token.

| Signed in as | Sees |
|---|---|
| Alice Fernando — Silver | own bookings and points |
| Raj Mehta — Platinum | the same, plus suite upgrade and 16:00 late check-out |
| Sam Okonkwo — front desk | any guest's booking, assign room, approve upgrade |

Then the prompts, in order:

1. **My bookings** / **My points** — same question, two guests, two answers
2. **Late check-out until 4pm** — Silver is refused, Platinum is granted
3. **Suite upgrade** — for Alice the tool is not in her list at all. Not a
   polite refusal: there is nothing there to call
4. **Someone else's booking** (`MER9KD71`, which is Raj's) — refused for
   Alice with *the same message as a code that does not exist*. Confirming a
   code is real but belongs to someone else is itself a leak
5. **Front desk only** — assign a room, add a note. Invisible to a guest

## Two layers, on purpose

The gateway decides which tools a caller sees, from the tier and role claims.
The Stay server *independently* refuses any booking that is not the caller's.

Worth saying out loud when someone asks why both: a demo that leaks another
guest's booking the moment a policy is detached would teach the wrong lesson.
A gateway enforces policy centrally; it does not excuse the service behind it
from checking.

## Per-user LLM cost

`LLM_SEND_USER_TOKEN=true` sends the guest's token to the LLM proxy as well,
once `jwt-auth` is attached to it. Spend is then attributed per person rather
than per application, and the header shows **"LLM billed to you"** instead of
"billed to the app".

Three levels of attribution exist across the two apps, and the contrast is
worth narrating rather than glossing:

| | Attribution | Where |
|---|---|---|
| `api-key-auth` | anonymous | chat agent |
| subscription | per application | either |
| `jwt-auth` | per user | here |

## Before you present

```bash
curl -s localhost:8081/health | python3 -m json.tool
curl -s localhost:8081/diag   | python3 -m json.tool
```

`/diag` checks config, that the issuer is reachable, and that the LLM proxy
answers. The MCP check needs a session, so sign in first and call it again
with the browser's cookie.

## Setup it needs

**An OIDC client in ThunderID** with redirect URI
`http://localhost:8081/callback` and scopes `openid profile email roles`.
The `roles` scope is not optional — it is what `mcp-authz` keys off for the
front-desk tools, and without it the staff login looks exactly like a guest
login and the best beat is silently missing.

**Three users**, whose `sub` claims must match the fixture data in
`demo/mcp/meridian_data.py`:

- `alice@meridianhotels.com` — Silver
- `raj@meridianhotels.com` — Platinum
- `frontdesk@meridianhotels.com` — front desk staff

Sessions are in memory. Restarting signs everyone out, which for a demo is a
feature: each run starts clean and nobody inherits the last presenter's
login.

`COOKIE_SECURE` must stay `false` on `http://localhost` — a Secure cookie is
silently dropped there and login appears to do nothing at all.
