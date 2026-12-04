# Meridian Hotels agents

The Agent Manager half of the demo: two agents and a chat page, deployed on
WSO2 Agent Manager from this directory into its Hotel Concierge project.

| Directory | Agent Manager name | Display name | What it is |
|---|---|---|---|
| `concierge/` | `concierge-reader` | Concierge Reader Agent | The concierge agent. Answers about the hotels, rooms and prices. |
| `concierge/` | `concierge-booking` | Concierge Booking Agent | The same code, deployed a second time. Can also create a booking. |
| `concierge-chat/` | `concierge-chat` | Concierge Chat | The hotel page with a chat that can talk to either agent, plus a side-by-side comparison page. Not an agent. |

The manifests used to create them are in `manifests/`.

## The point

The two agents are one program and one prompt. The only difference is the
role each agent's identity holds in Agent Manager: Concierge Booking covers
every tool, Concierge Reader everything except `create_booking`. Ask both to
book a room and one does it while the other is refused by the gateway, not by
its own instructions.

Nothing decides which agent a guest talks to: there is no orchestrator. The
chat on the hotel page has a Reader / Booking switch, and the conversation
carries over when you flip it, so you can get a quote from the reader, ask it
to book, see it refused, switch, and book. `compare.html` asks both agents
the same question at once.

## Who may call whom

Every hop is an identity that Agent Manager issued, checked by its gateway.
There are no API keys.

| Call | Credential | Checked by |
|---|---|---|
| Browser to the chat page | none; it is a public page | nothing |
| Chat page to an agent | a ThunderID token for the chat page's own identity | the agent endpoint's OAuth security |
| Agent to an MCP server | a ThunderID token for that agent's identity, with the scopes of its role | the MCP server's OAuth security, per tool |

The browser only ever talks to the chat page's backend (`api/chat/<agent>`),
so the agents cannot be called from the internet without a token.

## Where the hotel data comes from

The agents hold no data. Every answer comes from two MCP proxies in Agent
Manager, whose upstreams are the same servers the rest of the demo uses
(`demo/mcp`), run as a second copy on the Agent Manager VM by `make amp-mcp`:

| Proxy | Tools | Env var the agent reads |
|---|---|---|
| Concierge MCP | hotel information, amenities, dining, local recommendations | `MERIDIAN_CONCIERGE_URL` |
| Reservations MCP | room types, availability, rates, `create_booking` | `MERIDIAN_RESERVATIONS_URL` |

Agent Manager injects the two URLs when the proxies are attached to an agent,
along with the agent's own credentials (`AMP_AGENTID_*`). The agent exchanges
those for a token per proxy and never sees another agent's.

## Settings

| Variable | Used by | Meaning |
|---|---|---|
| `OPENAI_URL`, `OPENAI_API_KEY` | both agents | Set by Agent Manager when an LLM provider is attached; calls then go through its gateway. |
| `OPENAI_API_KEY_DEFAULT` | both agents | Only if no provider is attached: calls OpenAI directly. |
| `OPENAI_MODEL` | both agents | Defaults to `gpt-4o`. |
| `AGENTS_BASE` | chat page | Public address the agents are served under; each agent is `<base>/<name>/chat`. |
| `SYSTEM_PROMPT_VARIANT` | concierge | `broken` selects a weakened prompt, to show an evaluation score dropping. |

Each directory is built with the Python buildpack and started with
`python main.py`.
