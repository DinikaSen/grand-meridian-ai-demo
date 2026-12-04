# Synthetic Moesif analytics

Keeps the demo's Moesif workspace full of current, believable traffic, so
someone showing only the analytics has something to show without first
driving the apps. A cron job on the VM posts a few events every 15 minutes
straight to Moesif's collector. Nothing goes through the gateway, so it costs
no LLM tokens.

## What it produces

About 900 events a day, busier in working hours and lighter at weekends,
across every proxy in the demo:

| Proxy | Provider | Who appears as the user |
|---|---|---|
| Concierge Chat LLM Proxy (open and guardrailed) | OpenAI | anonymous, as in real traffic |
| My Meridian LLM Proxy | OpenAI | anonymous, as in real traffic |
| Support Copilot OpenAI Proxy | OpenAI | six support staff |
| Support Copilot Bedrock Proxy | Bedrock (Claude Haiku 4.5) | the same six support staff |
| Contact Center Assistant LLM Proxy | Bedrock (Claude Haiku 4.5) | seven contact-centre agents |
| Meridian Concierge, Reservations, Events and Venues (MCP) | | the calling application |
| Meridian Stay (MCP) | | the signed-in guest, or the front desk |

Mixed in at realistic rates: guardrail blocks (422) on the guardrailed
proxy, bad API keys (401), rate limits (429), provider errors, MCP callers
with no token (401) and tools refused by role (403).

## How close it is to real traffic

Each event copies what this gateway really sends. `captured-live-payload.ndjson`
is a capture of real calls through all ten proxies, with header values and
client address redacted. Two things differ on purpose:

- **Per-user LLM usage** on Support Copilot and Contact Center. The real
  proxies use an API key, which reports every caller as `anonymous`. The
  synthetic events name a member of staff so per-user dashboards work.
- **Headers.** Synthetic events carry only a user-agent.

Cost is the same on both. Every LLM proxy carries the `llm-cost` policy, and the
generator prices tokens from the same figures as the gateway's pricing file. The
capture was taken before the policy was added to the proxies, so its events show
no cost; `llm-cost` on the provider alone does not reach the proxy's event.

## Running it

    make moesif-synth        # install on the VM, start the cron job, run one tick

The job reads the Moesif application ID from the gateway's `api-platform.env`,
so synthetic and real events land in the same Moesif app.

By hand:

    export MOESIF_APPLICATION_ID=<collector application id>
    ./generate.py --mode backfill --days 30 --dry-run /tmp/preview.ndjson   # posts nothing
    ./generate.py --mode live --minutes 60 --limit 15                       # smoke test
    ./generate.py --mode backfill --days 30                                 # history, ONCE
    ./generate.py --mode live --minutes 15                                  # what cron runs

**Moesif events cannot be deleted.** Dry-run first, and backfill a Moesif app
only once: a second backfill doubles its history. The VM keeps a marker,
`/opt/wso2/moesif-synth/BACKFILLED`, recording when its Moesif app was backfilled
(4 December 2026, 30 days).

Log: `/var/log/moesif-synth.log` on the VM. To stop: `sudo rm /etc/cron.d/moesif-synth`.

## When the deployment changes

Proxy IDs, names and applications are written into the `CONFIGURE` block at
the top of `generate.py`. Recreating a proxy gives it a new ID; update the
block or Moesif will show the synthetic traffic under a proxy that no longer
exists.

The Support Copilot OpenAI Proxy was recreated on 4 December 2026, after the
backfill. Its history before that date sits in Moesif under the old proxy ID;
group charts by proxy name, not ID, and the two join up.
