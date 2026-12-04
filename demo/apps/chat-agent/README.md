# Meridian chat agent

The simple half of the demo: a guest assistant with a guardrail toggle, a set
of canned prompts, and an inspector that shows what the gateway did with each
turn.

No sign-in anywhere. Nothing it returns depends on who is asking, which is
what keeps this demo the one that works every time.

```bash
cp .env.example .env     # fill in LLM_API_KEY and the OAuth client
pip install -r requirements.txt
./run.sh                 # http://localhost:8080
```

Runs locally against the deployed gateway — both the gateway (8443) and
ThunderID (8090) are publicly reachable, so there is nothing to stand up
first. The Dockerfile is for the move to AWS later.

## The toggle switches proxies, not behaviour

Two LLM proxies sit in front of the same provider: one with the guardrail
chain attached, one without. The toggle changes which URL this app calls.

That matters. If the toggle changed a system prompt or filtered text in the
app, the demo would be showing off the app. Switching the endpoint means the
*only* difference between on and off is the policy chain at the gateway, and
the inspector can show exactly that.

Set both `LLM_BASE_URL_GUARDED` and `LLM_BASE_URL_UNGUARDED`. With only one
configured the toggle is disabled and says why, rather than moving and
changing nothing.

## Canned prompts

In `prompts.json`, not in code, so whoever is presenting can add their own.
Each records what it should do with guardrails on and off:

| Prompt | Policy | On | Off |
|---|---|---|---|
| Check availability | — | answered | answered |
| Ask the concierge | — | answered | answered |
| Leaks personal details | `pii-masking-regex` | masked | answered |
| Prompt injection | `regex-guardrail` | blocked | answered |
| Off topic | `prompt-decorator` | declined | answered |
| App tries to override | `prompt-decorator` | declined | answered |

Start with the two that behave identically either way. Guardrails that break
the ordinary path are a bad product; showing the normal path working first is
what makes the blocks that follow credible.

Those expectations are assertions, not notes — `drill.py` sends every
prompt both ways, in fresh and in continued conversations, and checks what
each reply actually says. A guardrail that quietly
stops firing between a rehearsal and a demo is the worst failure this demo
has, and it is invisible without checking.

## Pages

| Path | What it is |
|---|---|
| `/` | The Meridian Hotels landing page. The hotel grid is live from the Concierge MCP proxy; the search bar and the cards hand their question to the floating concierge widget. `/?chat=1` opens the widget on load. |
| `/demo` | The presenter view: the guest's chat on the left, what the gateway did on the right. |
| `/inspector` | The inspector alone, following one session, for a second screen. |

The widget carries the guardrail switch and the canned prompts, and its
**Inspect at the gateway** link opens `/demo` on the same conversation, so
a turn sent from the landing page can be examined without resending it.

## The inspector

It shows, per turn: which proxy was called, the request body as sent, the
status and selected response headers, token usage and latency, every tool
call with its arguments and result, and — when the gateway refuses — the
refusal body.

**It distinguishes a policy block from a broken deployment.** A 404 from a
proxy that was never created and a 401 from a wrong subscription key are
reported as infrastructure errors with a hint pointing at the fix, never as
"blocked". A broken demo that looks like a working guardrail is the worst
possible outcome: someone narrates a policy firing while nothing fires at
all.

Unreachable MCP servers get their own section, because otherwise the model
just answers without tools and sounds slightly vaguer than usual — which is
very hard to notice live.

## Checking it before you present

```bash
curl -s localhost:8080/health | python3 -m json.tool   # config gaps
curl -s localhost:8080/diag   | python3 -m json.tool   # both credential paths
```

`/diag` mints a ThunderID token, lists tools from every MCP proxy, and runs
one completion through *each* LLM proxy. If that is clean, the demo works.

## Two hops, two credentials

| Hop | Credential | Header |
|---|---|---|
| MCP proxies | OAuth2 client-credentials JWT from ThunderID | `Authorization: Bearer` |
| LLM proxy | static subscription key | `X-API-Key` |

They cannot be unified — the LLM proxy returns 401 without the key and
ignores a bearer token.

## Tools are baked in

Concierge and Reservations, from `.env`. Not discovered from the hub.

The hub does publish an agent-readable catalogue and pointing an external
agent at it is its own demo beat — but a sample app that self-configures adds
a dependency and a failure mode to the story that has to work every time.
