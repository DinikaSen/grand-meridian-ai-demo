# Meridian Hotels agents

The Agent Manager half of the demo: three agents and a chat page, deployed on
WSO2 Agent Manager from this directory.

| Directory | Agent Manager name | What it is |
|---|---|---|
| `concierge/` | `concierge-reader` | The concierge agent. Answers about the hotels, rooms and prices. |
| `concierge/` | `concierge-booking` | The same code, deployed a second time. Can also create a booking. |
| `orchestrator/` | `concierge-orchestrator` | Routes each guest message to one of the two and relays the reply. Has no tools. |
| `chat-widget/` | `chat-widget` | A static hotel page with the chat widget, and `compare.html`. Not an agent. |

## The point

`concierge-reader` and `concierge-booking` are one program and one prompt. The
only difference is the role each agent's identity holds at the Reservations
MCP proxy in Agent Manager: one role covers every tool, the other everything
except `create_booking`. Ask both to book a room and one does it while the
other is refused by the gateway, not by its own instructions.

`compare.html` shows that side by side. The orchestrator shows the usual way
round it: route the message to the agent that is allowed to act.

## Where the hotel data comes from

The agents hold no data. Every answer comes from two MCP proxies in Agent
Manager, whose upstreams are the same servers the rest of the demo uses
(`demo/mcp`), run as a second copy on the Agent Manager VM by `make amp-mcp`:

| Proxy | Tools | Env var the agent reads |
|---|---|---|
| Meridian Concierge | hotel information, amenities, dining, local recommendations | `MERIDIAN_CONCIERGE_URL` |
| Meridian Reservations | room types, availability, rates, `create_booking` | `MERIDIAN_RESERVATIONS_URL` |

Agent Manager injects the two URLs when the proxies are attached to an agent,
along with the agent's own credentials (`AMP_AGENTID_*`). The agent exchanges
those for a token per proxy and never sees another agent's.

## Settings

| Variable | Used by | Meaning |
|---|---|---|
| `OPENAI_URL`, `OPENAI_API_KEY` | all agents | Set by Agent Manager when an LLM provider is attached; calls then go through its gateway. |
| `OPENAI_API_KEY_DEFAULT` | all agents | Only if no provider is attached: calls OpenAI directly. |
| `OPENAI_MODEL` | all agents | Defaults to `gpt-4o`. |
| `AVAILABILITY_AGENT_URL`, `BOOKING_AGENT_URL` | orchestrator | The `/chat` URLs of `concierge-reader` and `concierge-booking`. |
| `SYSTEM_PROMPT_VARIANT` | concierge | `broken` selects a weakened prompt, to show an evaluation score dropping. |

Each directory is built with the Python buildpack and started with
`python main.py`.
