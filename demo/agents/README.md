# Meridian Hotels agents

The Agent Manager half of the demo: two agents, deployed on WSO2 Agent Manager
from this directory into its Hotel Concierge project. The web page that talks
to them is an ordinary app, in `demo/apps/agents-chat`.

| Directory | Agent Manager name | Display name | Type | What it is |
|---|---|---|---|---|
| `concierge/` | `concierge-agent` | Concierge Agent | Chat API | The guest-facing agent. Answers about the hotels, rooms and prices. May not book. |
| `booking/` | `booking-agent` | Booking Agent | A2A | Creates bookings for other agents. Not guest-facing. |

The manifests used to create them are in `manifests/`.

## The point

Least privilege, and what an agent does when it runs into it.

The concierge talks to guests, so its role is read-only. Ask it to book a room
and this happens, in one turn:

1. It calls `create_booking`. The gateway refuses (403): the Concierge role does
   not include that tool.
2. It hands the booking to the Booking Agent over A2A, signed with its own
   identity.
3. The Booking Agent, whose Booking role does include the tool, makes the
   booking and returns the confirmation.
4. The concierge tells the guest.

Nothing in the concierge's prompt stops it trying to book; the refusal comes
from Agent Manager. The chat page shows these steps under the reply.

The chat page also has a guardrails switch. The same LLM provider is attached
to the concierge twice, once with guardrails on the attachment (prompt
injection block, card-number masking, a topic rule) and once without, and each
message says which to use.

## Who may call whom

Every hop is an identity checked by Agent Manager's gateway. There are no API
keys.

| Call | Credential | Checked by |
|---|---|---|
| Browser to the web app | none; it is a public page | nothing |
| Web app to the Concierge Agent | a ThunderID token for the app's own application (client credentials) | the agent endpoint's OAuth security |
| Concierge Agent to an MCP server | a ThunderID token for the concierge's identity, with the scopes of its role | the MCP server's OAuth security, per tool |
| Concierge Agent to the Booking Agent (A2A) | a ThunderID token for the concierge's identity | the Booking Agent endpoint's OAuth security |
| Booking Agent to the Reservations MCP server | a ThunderID token for the booking agent's identity, with the scopes of its role | the MCP server's OAuth security, per tool |

One limit worth knowing: on the agent-to-agent hop the gateway authenticates
the caller but has no roles or scopes for agents. Any identity from this
environment's ThunderID may call the Booking Agent. Per-tool rules exist only
for MCP servers.

## Where the hotel data comes from

The agents hold no data. Every answer comes from two MCP servers registered in
Agent Manager, whose upstreams are the same servers the rest of the demo uses
(`demo/mcp`), run as a second copy on the Agent Manager VM by `make amp-mcp`:

| MCP server | Tools | Env var the agent reads | Attached to |
|---|---|---|---|
| Concierge MCP | hotel information, amenities, dining, local recommendations | `MERIDIAN_CONCIERGE_URL` | Concierge Agent |
| Reservations MCP | room types, availability, rates, `create_booking` | `MERIDIAN_RESERVATIONS_URL` | both |

Agent Manager injects the URLs when the servers are attached to an agent,
along with the agent's own credentials (`AMP_AGENTID_*`). The agent exchanges
those for a token per server and never sees another agent's.

| Role | Scopes | Held by |
|---|---|---|
| Concierge | `meridian-concierge:read`, `meridian-reservations:read` | Concierge Agent |
| Booking | the same, plus `meridian-reservations:book` (covers only `create_booking`) | Booking Agent |

## Settings

| Variable | Used by | Meaning |
|---|---|---|
| `OPENAI_URL`, `OPENAI_API_KEY` | both | Set by Agent Manager when the LLM provider is attached; calls then go through its gateway. |
| `OPENAI_GUARDED_URL`, `OPENAI_GUARDED_API_KEY` | concierge | The same provider attached a second time, with guardrails on the attachment. |
| `OPENAI_API_KEY_DEFAULT` | both | Only if no provider is attached: calls OpenAI directly. |
| `OPENAI_MODEL` | both | Defaults to `gpt-4o`. |
| `BOOKING_AGENT_URL` | concierge | Address the Booking Agent is served under; its A2A JSON-RPC endpoint is `<url>/rpc`. |
| `SYSTEM_PROMPT_VARIANT` | concierge | `broken` selects a weakened prompt, to show an evaluation score dropping. |

Each directory is built with the Python buildpack and started with
`python main.py`.
