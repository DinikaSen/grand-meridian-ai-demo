# Meridian Concierge — API Portal / MCP hub entry

In the API Portal: **Settings → MCP Servers → + Add MCP Server**. Upload
`meridian-concierge-definition.yaml` as the **definition** and fill the form with the values
below.

| Field | Value |
|---|---|
| Name | `Meridian Concierge` |
| Version | `v1.0` |
| Type | `Mcp` |
| Description | This MCP provides public information about Meridian Hotels properties: addresses, check-in times, amenities with opening hours, restaurants and bars, and the concierge desk's own local recommendations. Covers all five properties: London, New York, Singapore, Dubai and Colombo. No sign-in required. |
| Production URL | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-concierge/mcp` |
| Sandbox URL | *(leave empty)* |
| Tags | `hospitality, hotel-info, concierge, public` |
| Labels | `default` |
| Applicable subscription plans | Bronze, Silver, Gold |
| Agent visibility | `VISIBLE` |
| Technical owner | *(your choice)* |

**Who it is for:** any agent or developer; the easy first one to try. Used by the Meridian chat agent.

## Tools

| Tool | Purpose |
|---|---|
| `list_properties` | The chain's hotels, optionally by city or country |
| `get_property_info` | Address, phone, check-in and check-out times, room types |
| `get_amenities` | Pool, spa, gym, parking and Wi-Fi with opening hours |
| `get_dining` | Restaurants and bars, hours, dress code, whether to book |
| `get_local_recommendations` | Concierge picks nearby: restaurants, culture, family, outdoors |

The definition is generated from the gateway's own `tools/list` by
`generate.py`, so it matches what the proxy advertises. Re-run it after
changing a tool or its docstring in `demo/mcp/`, then upload the new file.
