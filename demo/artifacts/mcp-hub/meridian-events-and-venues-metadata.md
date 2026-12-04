# Meridian Events and Venues — API Portal / MCP hub entry

In the API Portal: **Settings → MCP Servers → + Add MCP Server**. Upload
`meridian-events-and-venues-definition.yaml` as the **definition** and fill the form with the values
below.

| Field | Value |
|---|---|
| Name | `Meridian Events and Venues` |
| Version | `v1.0` |
| Type | `Mcp` |
| Description | This MCP provides meeting rooms and event spaces across Meridian Hotels, for corporate event planners and travel managers. Search spaces by capacity and layout (theatre, banquet, cabaret, boardroom, u-shape), check a date, compare catering packages and AV hire, and estimate the total cost of an event. Property codes: MER-LON (London), MER-NYC (New York), MER-SIN (Singapore), MER-DXB (Dubai), MER-CMB (Colombo). Requires sign-in: send an OAuth 2.0 bearer token issued by Meridian's identity provider (ThunderID). Transport: streamable HTTP. Any signed-in application or user may call every tool. |
| Production URL | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-events-and-venues/mcp` |
| Sandbox URL | *(leave empty)* |
| Tags | `hospitality, events, meetings, venues, catering, corporate` |
| Labels | `default` |
| Applicable subscription plans | Bronze, Silver, Gold |
| Agent visibility | `VISIBLE` |
| Technical owner | *(your choice)* |

**Documentation to attach:** `meridian-events-and-venues-getting-started.md` (this file is upload instructions and should not be attached to the entry).

**Who it is for:** event-planning and corporate travel agents. Not used by either sample app: it is the entry an outside agent discovers in the catalogue.

## Tools

| Tool | Purpose |
|---|---|
| `list_event_spaces` | Spaces at a property, filterable by capacity and layout |
| `get_space_details` | Dimensions, ceiling height, capacities and day rate |
| `check_space_availability` | Whether a space is free on a date |
| `list_catering_packages` | Packages with per-person price and minimum numbers |
| `list_av_equipment` | AV hire with day rates |
| `estimate_event_cost` | Room hire plus catering, with capacity and minimums checked |

The definition is generated from the gateway's own `tools/list` by
`generate.py`, so it matches what the proxy advertises. Re-run it after
changing a tool or its docstring in `demo/mcp/`, then upload the new file.
