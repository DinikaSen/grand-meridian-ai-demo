#!/usr/bin/env python3
"""
Synthetic Moesif analytics for the Meridian demo.

Posts events straight to Moesif's Collector API, so that someone showing only
the analytics always has current, believable data to show. Nothing goes
through the gateway: no LLM tokens are spent and no provider keys are needed.

Every event is modelled on what this gateway really sends. On 2026-12-04 the
gateway's Moesif publisher was pointed at a local sink, real calls were driven
through all ten proxies (OpenAI, Bedrock and MCP, including blocked and
unauthorised ones), and the payload was read off the wire. A sanitised copy is
beside this script as captured-live-payload.ndjson. Field names, the
`ai_context` block, the `error` block a guardrail or an auth policy produces,
and the shape of an MCP session all come from there.

Three deliberate departures from the capture, each for a dashboard that would
otherwise stay empty or a secret that should not travel:

  * llmCost.  No proxy carries the llm-cost policy, so real events have no
    cost. Synthetic ones carry a cost worked out from each model's list
    price, because cost per model and per user is what an analytics demo is
    usually asked for. Attach llm-cost to the proxies and real traffic will
    match.
  * Per-user LLM calls on Support Copilot and the Contact Centre Assistant.
    Their real proxies use api-key-auth, which reports "anonymous". The demo
    wants per-agent usage on those two stories, so synthetic events carry a
    staff user. The guest-facing proxies stay anonymous, as they really are.
  * Request headers.  The real publisher sends request headers, including
    the caller's x-api-key and bearer token. Synthetic events send only a
    user-agent.

`session_token` is set to the client IP: Moesif's "unique consumers over
time" only plots events that carry it, and the live publisher omits it.

Usage
-----
  export MOESIF_APPLICATION_ID=<collector application id>
  ./generate.py --mode backfill --days 30 --dry-run /tmp/preview.ndjson
  ./generate.py --mode live --minutes 60 --limit 15       # smoke test
  ./generate.py --mode backfill --days 30                 # once per Moesif app
  ./generate.py --mode live --minutes 15                  # what cron runs

MOESIF EVENTS CANNOT BE DELETED. Dry-run first, smoke-test a handful, and run
the backfill once: running it twice doubles the history.

Exit status is non-zero if any batch fails, so cron reports it.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import ssl
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

COLLECTOR = os.environ.get("MOESIF_COLLECTOR_URL", "https://api.moesif.net/v1/events/batch")
BATCH_SIZE = 100
MCP_PROTOCOL = "2025-11-25"

# ---------------------------------------------------------------------------
# CONFIGURE: what is deployed. IDs, names, contexts and applications are the
# ones in the capture, i.e. what the gateway itself reports. Recreate a proxy
# and its apiId changes; refresh this block or Moesif's drill-through stops
# lining up. To re-read them:
#   curl -u admin:<password> http://localhost:9090/llm-proxies   (on the VM)
#   curl -u admin:<password> http://localhost:9090/mcp-proxies
# Tool names are the servers' real ones (demo/artifacts/mcp-hub/*.yaml).
# ---------------------------------------------------------------------------
GPT_MINI, GPT_4O = "gpt-4o-mini-2024-07-18", "gpt-4o-2024-08-06"
HAIKU = "eu.anthropic.claude-haiku-4-5-20251001-v1:0"

# USD per token (input, output), from the providers' list prices.
PRICES = {GPT_MINI: (0.15e-6, 0.60e-6), GPT_4O: (2.50e-6, 10.0e-6), HAIKU: (1.00e-6, 5.00e-6)}

APP_CONCIERGE = ("34549d98-d83e-46f2-b3a8-1638def72999", "Concierge Chat App")
APP_MY_MERIDIAN = ("7842767d-c7f2-4a56-863a-40cda61b78d7", "My Meridian Loyalty App")
APP_COPILOT = ("2f28f236-248a-4cd6-b80c-5b7230fad842", "Support Copilot")

LLM = {
    "concierge_open": {
        "apiId": "01a23e50-1af7-7953-b340-dd390b2a8ffb", "apiName": "Concierge Chat LLM Proxy",
        "apiContext": "/default/concierge-chat-llm-proxy", "vendor": "openai", "provider": "openai",
        "models": [(GPT_MINI, 9), (GPT_4O, 1)], "app": APP_CONCIERGE, "users": None,
        # prompt tokens, completion tokens, backend latency ms: typical values
        "shape": (900, 110, 1100), "guardrail_rate": 0.0,
    },
    "concierge_guarded": {
        "apiId": "01a23e92-a6bb-73a6-886e-e96950a31faf", "apiName": "Concierge Chat LLM Proxy - Guradrailed",
        "apiContext": "/default/concierge-chat-llm-proxy-guradrailed", "vendor": "openai", "provider": "openai",
        "models": [(GPT_MINI, 1)], "app": APP_CONCIERGE, "users": None,
        "shape": (1050, 105, 1250), "guardrail_rate": 0.06,
    },
    "my_meridian": {
        "apiId": "01a23e56-3c6e-7ad4-ab31-33d08f87fba0", "apiName": "My Meridian LLM Proxy",
        "apiContext": "/default/my-meridian-llm-proxy", "vendor": "openai", "provider": "openai",
        "models": [(GPT_MINI, 1)], "app": APP_MY_MERIDIAN, "users": None,
        "shape": (1700, 90, 1150), "guardrail_rate": 0.0,
    },
    "copilot_openai": {
        "apiId": "01a23e69-4166-7963-b84d-01a14704eb9c", "apiName": "Support Copilot OpenAI Proxy",
        "apiContext": "/default/support-copilot-openai-proxy", "vendor": "openai", "provider": "openai",
        "models": [(GPT_MINI, 4), (GPT_4O, 1)], "app": APP_COPILOT, "users": "support",
        "shape": (620, 180, 1400), "guardrail_rate": 0.0,
    },
    "copilot_bedrock": {
        "apiId": "01a23e68-7f41-7618-b5dd-5281561f8faa", "apiName": "Support Copilot Bedrock Proxy",
        "apiContext": "/default/support-copilot-bedrock-proxy", "vendor": "awsbedrock", "provider": "bedrock_converse",
        "models": [(HAIKU, 1)], "app": APP_COPILOT, "users": "support",
        "shape": (540, 210, 1250), "guardrail_rate": 0.0,
    },
    "contact_centre": {
        "apiId": "01a23e65-4163-75c1-a650-7b974eb10964", "apiName": "Contact Center Assistant LLM Proxy",
        "apiContext": "/default/contact-center-assistant-llm-proxy", "vendor": "awsbedrock", "provider": "bedrock_converse",
        # The capture shows no application on this proxy, so none is invented.
        "models": [(HAIKU, 1)], "app": None, "users": "contact",
        "shape": (480, 150, 950), "guardrail_rate": 0.0,
    },
}

MCP = {
    "concierge": {
        "apiId": "01a23e4c-9b3f-7956-a75a-2a065fd883d2", "apiName": "Meridian Concierge",
        "apiContext": "/default/meridian-concierge", "serverName": "meridian-concierge", "callers": "apps",
        "tools": [("list_properties", 10), ("get_property_info", 7), ("get_amenities", 6),
                  ("get_dining", 5), ("get_local_recommendations", 5)],
        "denied": [],
    },
    "reservations": {
        "apiId": "01a23e4d-16eb-707a-b733-391be7090ad6", "apiName": "Meridian Reservations",
        "apiContext": "/default/meridian-reservations", "serverName": "meridian-reservations", "callers": "apps",
        "tools": [("search_availability", 12), ("list_room_types", 6), ("get_rate_details", 5)],
        # create_booking needs a signed-in user; an app's own token is refused.
        "denied": [("create_booking", 1)],
    },
    "events": {
        "apiId": "01a23e4e-8f97-7bfe-b203-1223433590fa", "apiName": "Meridian Events and Venues",
        "apiContext": "/default/meridian-events-and-venues", "serverName": "meridian-events", "callers": "agents",
        "tools": [("list_event_spaces", 9), ("get_space_details", 6), ("check_space_availability", 6),
                  ("estimate_event_cost", 5), ("list_catering_packages", 4), ("list_av_equipment", 3)],
        "denied": [],
    },
    "stay": {
        "apiId": "01a23e4d-fa00-77a0-8bfb-697d2613c68d", "apiName": "Meridian Stay",
        "apiContext": "/default/meridian-stay", "serverName": "meridian-stay", "callers": "guests",
        "tools": [("get_my_bookings", 12), ("get_my_loyalty", 8), ("get_my_preferences", 4),
                  ("request_late_checkout", 3), ("modify_my_booking", 2), ("set_my_preferences", 2),
                  ("cancel_my_booking", 1)],
        # What a guest without the role is refused by mcp-authz.
        "denied": [("request_suite_upgrade", 3), ("find_booking", 1)],
    },
}

# Event-level shares, roughly. An MCP pick emits a whole session (about nine
# events), so MCP weights below are per SESSION and already divided down.
MIX = [
    ("llm:concierge_guarded", 20), ("llm:concierge_open", 6), ("llm:my_meridian", 9),
    ("llm:copilot_openai", 9), ("llm:copilot_bedrock", 8), ("llm:contact_centre", 12),
    ("mcp:concierge", 1.5), ("mcp:reservations", 1.3), ("mcp:stay", 1.1), ("mcp:events", 0.5),
]

# ---------------------------------------------------------------------------
# People and callers
# ---------------------------------------------------------------------------
# Guests of the hotel chain: outside addresses. The two real demo users lead.
GUESTS = [("alice@abc.com", 14), ("raj@abc.com", 12), ("mei.tanaka@abc.com", 9), ("omar.haddad@abc.com", 8),
          ("lucia.romero@abc.com", 7), ("daniel.osei@abc.com", 7), ("hannah.berg@abc.com", 6),
          ("vikram.nair@abc.com", 6), ("chloe.martin@abc.com", 5), ("tomasz.nowak@abc.com", 4)]
# Hotel staff: company addresses.
SUPPORT = [("nadia.silva@meridianhotels.com", 12), ("james.oduya@meridianhotels.com", 10),
           ("farah.khan@meridianhotels.com", 9), ("li.wei@meridianhotels.com", 7),
           ("sofia.greco@meridianhotels.com", 6), ("ben.carter@meridianhotels.com", 5)]
CONTACT = [("amara.perera@meridianhotels.com", 12), ("diego.alvarez@meridianhotels.com", 11),
           ("yuki.sato@meridianhotels.com", 9), ("grace.mensah@meridianhotels.com", 8),
           ("noah.fischer@meridianhotels.com", 7), ("ines.costa@meridianhotels.com", 6),
           ("arjun.rao@meridianhotels.com", 5)]
FRONT_DESK = "frontdesk@meridianhotels.com"
USER_POOLS = {"support": SUPPORT, "contact": CONTACT}

# Applications calling MCP with their own identity. The first is the real
# concierge agent's ThunderID subject, as it appears in the capture.
APP_SUBJECTS = [("01a23edf-37b4-7fc4-8f31-200579d2da71", 70), ("01a2400a-5c1e-7b90-a1d4-93be02c7f1aa", 30)]
AGENT_SUBJECTS = [("01a2401c-88f2-7d13-b0e6-4a71c95d2e07", 55), ("01a24031-0b6d-7a48-9f2c-d1e8a3764b55", 45)]

CLIENTS = [({"name": "mcp", "version": "0.1.0"}, 60), ({"name": "claude-ai", "version": "1.0.0"}, 22),
           ({"name": "mcp-inspector", "version": "0.17.2"}, 18)]
CLIENT_UA = {"mcp": "python-httpx2/2.17.1", "claude-ai": "Claude-User", "mcp-inspector": "node"}

CLIENT_IPS = [("81.2.69.142", 22), ("52.208.206.47", 18), ("172.105.69.26", 11), ("64.227.32.66", 10),
              ("139.59.250.28", 9), ("18.139.47.22", 9), ("3.25.181.90", 7), ("51.158.120.14", 7),
              ("112.134.200.14", 7)]

LLM_STATUSES = [(200, 94), (401, 2), (429, 2), (502, 1), (400, 1)]


# How busy each UTC hour is, relative to the peak. The floor is deliberate: a
# hotel chain has guests in every time zone, and whoever opens Moesif at an
# odd hour should still find the last fifteen minutes populated.
HOUR_W = {0: .30, 1: .30, 2: .30, 3: .32, 4: .36, 5: .42, 6: .50, 7: .62, 8: .80, 9: 1.0, 10: .98,
          11: .92, 12: .78, 13: .82, 14: .88, 15: .90, 16: .86, 17: .82, 18: .72, 19: .60, 20: .48,
          21: .40, 22: .34, 23: .30}
WEEKEND = 0.6


def weighted(pairs):
    vals, wts = zip(*pairs)
    return random.choices(vals, weights=wts, k=1)[0]


def stamp(t):
    """The live publisher sends microseconds and a Z suffix."""
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def jitter(x, spread=0.35, lo=1):
    return max(lo, int(round(x * random.uniform(1 - spread, 1 + spread))))


def pick_time(start, end):
    """Busiest 08:00-18:00 UTC, quieter overnight, lighter at weekends."""
    span = (end - start).total_seconds()
    t = start
    for _ in range(40):
        t = start + timedelta(seconds=random.random() * span)
        if random.random() < HOUR_W[t.hour] * (WEEKEND if t.weekday() >= 5 else 1.0):
            return t
    return t


def base_md(art, api_type):
    return {"apiContext": art["apiContext"], "apiId": art["apiId"], "apiName": art["apiName"],
            "apiType": api_type, "apiVersion": "v1.0", "commonName": "N/A",
            "correlationId": str(uuid.uuid4()), "projectId": "", "subType": api_type}


def envelope(uri, verb, t, duration_ms, status, user, ip, md, user_agent):
    return {
        "request": {"time": stamp(t), "uri": uri, "verb": verb,
                    "headers": {"user-agent": user_agent}, "api_version": "v1.0", "ip_address": ip},
        "response": {"time": stamp(t + timedelta(milliseconds=duration_ms)), "status": status,
                     "headers": {}, "body": None},
        "user_id": user,
        "session_token": ip,
        "metadata": md,
    }


def error_md(md, status, message, wso2_code, err_type, summary, policy, phase, error_type, req, res):
    """The block a gateway policy leaves on a refused request, as captured."""
    md["error"] = {"errorCode": status, "errorMessage": message, "wso2ErrorCode": wso2_code, "type": err_type,
                   "direction": "Request", "summary": summary, "policy": policy, "policyPhase": phase,
                   "source": "gateway"}
    md.update({"errorCode": status, "errorMessage": message, "errorType": error_type,
               "requestSize": req, "responseContentType": "application/json", "responseSize": res})
    return md


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------
def build_llm_event(key, t):
    art = LLM[key]
    ip = weighted(CLIENT_IPS)
    user = weighted(USER_POOLS[art["users"]]) if art["users"] else "anonymous"
    model = weighted(art["models"])
    is_bedrock = art["vendor"] == "awsbedrock"
    path = f"/model/{model}/converse" if is_bedrock else "/chat/completions"
    uri = art["apiContext"] + path
    md = base_md(art, "LlmProxy")
    if art["app"]:
        md["applicationId"], md["applicationName"] = art["app"]
    ua = "python-httpx2/2.17.1"

    # A guardrail stopping the request before it reaches the model.
    if art["guardrail_rate"] and random.random() < art["guardrail_rate"]:
        error_md(md, 422, "UNCLASSIFIED", 906205, "guardrail", "Violation of regular expression detected",
                 "regex-guardrail", "request_body", "OTHER", jitter(190, .3), 489)
        md["error"]["guardrail"] = {"name": "regex-guardrail", "action": "GUARDRAIL_INTERVENED",
                                    "reason": "Violation of regular expression detected."}
        md["guardrailName"], md["isGuardrailHit"] = "regex-guardrail", True
        return envelope(art["apiContext"], "POST", t, 1, 422, user, ip, md, ua)

    status = weighted(LLM_STATUSES)
    if status == 401:
        error_md(md, 401, "AUTHENTICATION_FAILURE", 900902, "authentication", "Valid API key required",
                 "api-key-auth", "request_headers", "AUTH", 0, 59)
        md.pop("applicationId", None), md.pop("applicationName", None)
        return envelope(art["apiContext"], "POST", t, 1, 401, "anonymous", ip, md, ua)
    if status == 429:
        error_md(md, 429, "RESOURCE_THROTTLED", 900802, "throttling", "Rate limit exceeded",
                 "token-based-ratelimit", "request_headers", "THROTTLE", jitter(900, .4), 52)
        return envelope(art["apiContext"], "POST", t, 1, 429, user, ip, md, ua)

    p_tok, c_tok, backend = art["shape"]
    prompt, completion, backend = jitter(p_tok, .55), jitter(c_tok, .7), jitter(backend, .45, 150)
    req_med, res_med, res_lat = random.randint(1, 4), random.randint(0, 2), random.randint(1, 3)
    md.update({"apiResourceTemplate": uri, "backendLatency": backend, "duration": backend + req_med + res_med,
               "isEgress": True, "requestMediationLatency": req_med, "requestSize": jitter(prompt * 4.2, .2),
               "responseContentType": "application/json", "responseLatency": res_lat,
               "responseMediationLatency": res_med})
    if status != 200:
        # The provider answered with an error: counted, but no usage to report.
        md.update({"errorCode": status, "errorMessage": "UNCLASSIFIED", "errorType": "OTHER",
                   "responseSize": jitter(180, .3)})
        return envelope(uri, "POST", t, md["duration"], status, user, ip, md, ua)

    in_price, out_price = PRICES[model]
    md["aiMetadata"] = {"model": model, "vendorName": art["vendor"], "vendorVersion": "v1.0",
                        "llmCost": round(prompt * in_price + completion * out_price, 8)}
    md["aiTokenUsage"] = {"totalTokens": prompt + completion, "promptTokens": prompt,
                          "completionTokens": completion, "hour": t.hour}
    md["responseSize"] = jitter(520 + completion * 4.6, .15)
    ev = envelope(uri, "POST", t, md["duration"], 200, user, ip, md, ua)
    ev["ai_context"] = {"provider": art["provider"], "model": model, "model_type": "chat",
                        "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                                  "total_tokens": prompt + completion}}
    return ev


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------
def build_mcp_session(key, t):
    """One client session, in the order the capture shows: initialize,
    notifications/initialized, tools/list, some tools/call, then the client's
    GET stream and its DELETE to close the session."""
    art = MCP[key]
    uri = art["apiContext"] + "/mcp"
    client = weighted(CLIENTS)
    ua = CLIENT_UA[client["name"]]
    ip = weighted(CLIENT_IPS)
    session_id = uuid.uuid4().hex
    if art["callers"] == "guests":
        user = FRONT_DESK if random.random() < 0.08 else weighted(GUESTS)
    elif art["callers"] == "agents":
        user = weighted(AGENT_SUBJECTS)
    else:
        user = weighted(APP_SUBJECTS)

    # An unauthenticated caller: mcp-auth turns it away at the first request.
    if random.random() < 0.025:
        md = error_md(base_md(art, "Mcp"), 401, "AUTHENTICATION_FAILURE", 900902, "authentication",
                      "Authentication failed", "mcp-auth", "request_headers", "AUTH", jitter(150, .1), 58)
        md["mcpAnalytics"] = {"jsonRpcMethod": "initialize"}
        return [envelope(art["apiContext"], "POST", t, 1, 401, "anonymous", ip, md, ua)]

    events = []
    cur = t

    def ok(verb, analytics, ctype, req, res, backend, who, status=200):
        nonlocal cur
        md = base_md(art, "Mcp")
        req_med, res_med, res_lat = random.randint(0, 2), random.randint(0, 1), random.randint(1, 3)
        md.update({"apiResourceTemplate": uri, "backendLatency": backend, "duration": backend + req_med + res_lat,
                   "mcpAnalytics": dict(analytics, sessionId=session_id), "requestMediationLatency": req_med,
                   "requestSize": req, "responseContentType": ctype, "responseLatency": res_lat,
                   "responseMediationLatency": res_med, "responseSize": res})
        events.append(envelope(uri, verb, cur, md["duration"], status, who, ip, md, ua))

    # The gateway reports "anonymous" on the handshake even for a token-bearing
    # client (as captured); the user appears from the first tool call on.
    ok("POST", {"clientInfo": {"name": client["name"], "requestedProtocolVersion": MCP_PROTOCOL,
                               "version": client["version"]},
                "isError": False, "jsonRpcMethod": "initialize", "resultType": "complete",
                "serverInfo": {"name": art["serverName"], "protocolVersion": MCP_PROTOCOL}},
       "text/event-stream", jitter(152, .08), jitter(279, .05), random.randint(2, 7), "anonymous")
    cur += timedelta(milliseconds=random.randint(8, 40))
    ok("POST", {"jsonRpcMethod": "notifications/initialized"}, "application/json", 54, 0,
       random.randint(1, 3), "anonymous", status=202)
    cur += timedelta(milliseconds=random.randint(10, 60))
    ok("POST", {"capability": "TOOL", "isError": False, "jsonRpcMethod": "tools/list", "resultType": "complete"},
       "text/event-stream", 46, jitter(3200 + 900 * len(art["tools"]), .1), random.randint(2, 6), "anonymous")

    n_calls = random.choices([1, 2, 3, 4, 5, 6], weights=[14, 24, 24, 18, 12, 8])[0]
    for _ in range(n_calls):
        cur += timedelta(seconds=random.uniform(1.2, 22))
        # A tool this caller is not allowed: refused by mcp-authz, never forwarded.
        if art["denied"] and user != FRONT_DESK and random.random() < 0.07:
            md = error_md(base_md(art, "Mcp"), 403, "AUTHORIZATION_FAILURE", 900910, "authorization",
                          "Forbidden: insufficient permissions to access this MCP resource", "mcp-authz",
                          "request_headers", "AUTH", jitter(190, .15), 97)
            md["mcpAnalytics"] = {"capability": "TOOL", "capabilityName": weighted(art["denied"]),
                                  "jsonRpcMethod": "tools/call", "sessionId": session_id}
            events.append(envelope(art["apiContext"], "POST", cur, 1, 403, user, ip, md, ua))
            continue
        tool = "find_booking" if user == FRONT_DESK and random.random() < 0.7 else weighted(art["tools"])
        is_err = random.random() < 0.03
        ok("POST", {"capability": "TOOL", "capabilityName": tool, "isError": is_err,
                    "jsonRpcMethod": "tools/call", "resultType": "complete"},
           "text/event-stream", jitter(120, .3), jitter(900, .7), random.randint(2, 9), user)

    # The client's server-sent-events stream and its goodbye.
    cur += timedelta(milliseconds=random.randint(20, 200))
    ok("GET", {}, "text/event-stream", 0, 0, random.randint(300, 900), user)
    cur += timedelta(milliseconds=random.randint(5, 60))
    ok("DELETE", {}, "application/json", 0, 0, random.randint(1, 4), user)
    return events


def generate(start, end, total):
    out = []
    while len(out) < total:
        kind, key = weighted(MIX).split(":")
        t = pick_time(start, end)
        out += build_mcp_session(key, t) if kind == "mcp" else [build_llm_event(key, t)]
    out.sort(key=lambda e: e["request"]["time"])
    return out


def tls_context():
    """A verifying context that also works where Python ships no CA bundle."""
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats().get("x509_ca", 0) == 0:
        for candidate in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/cert.pem",
                          "/etc/ssl/certs/ca-certificates.crt"):
            if candidate and os.path.exists(candidate):
                ctx.load_verify_locations(candidate)
                break
    return ctx


def post(batch, app_id, ctx, timeout=30):
    req = urllib.request.Request(
        COLLECTOR, data=json.dumps(batch).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Moesif-Application-Id": app_id}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.status


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=("backfill", "live"), required=True)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--minutes", type=int, default=15)
    p.add_argument("--per-day", type=int, default=900)
    p.add_argument("--limit", type=int, help="cap total events (smoke tests)")
    p.add_argument("--dry-run", metavar="FILE", nargs="?", const="-")
    p.add_argument("--seed", type=int)
    args = p.parse_args()
    if args.seed is not None:
        random.seed(args.seed)

    app_id = os.environ.get("MOESIF_APPLICATION_ID", "").strip()
    if not app_id and not args.dry_run:
        sys.exit("MOESIF_APPLICATION_ID is not set (and --dry-run was not given)")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if args.mode == "backfill":
        start, end, total = now - timedelta(days=args.days), now, args.days * args.per_day
    else:
        start, end = now - timedelta(minutes=args.minutes), now
        # Scale the daily rate to this window by how busy this time of day is,
        # so the trickle follows the same daily rhythm as the backfill.
        share = HOUR_W[now.hour] / sum(HOUR_W.values())
        if now.weekday() >= 5:
            share *= WEEKEND
        expected = args.per_day * share * args.minutes / 60
        total = int(expected) + (1 if random.random() < expected - int(expected) else 0)
    if args.limit:
        total = min(total, args.limit)

    events = generate(start, end, total) if total > 0 else []

    if args.dry_run:
        out = sys.stdout if args.dry_run == "-" else open(args.dry_run, "w", encoding="utf-8")
        for e in events:
            out.write(json.dumps(e) + "\n")
        if out is not sys.stdout:
            out.close()
            print(f"{len(events)} events -> {args.dry_run} (nothing posted)")
        return 0

    ctx = tls_context()
    sent = failed = 0
    for i in range(0, len(events), BATCH_SIZE):
        chunk = events[i:i + BATCH_SIZE]
        try:
            post(chunk, app_id, ctx)
            sent += len(chunk)
        except urllib.error.HTTPError as exc:
            failed += len(chunk)
            print(f"batch {i // BATCH_SIZE}: HTTP {exc.code} {exc.read()[:200]!r}", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            failed += len(chunk)
            print(f"batch {i // BATCH_SIZE}: {exc}", file=sys.stderr)

    print(f"{now:%Y-%m-%dT%H:%MZ} sent {sent}, failed {failed}, "
          f"window {start:%Y-%m-%d %H:%M} .. {end:%Y-%m-%d %H:%M} UTC")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
